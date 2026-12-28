#!/usr/bin/env bash
# Build and test the Black Star NVR image from this source tree, then download the face models.
# Needs only Docker (with BuildKit, the default since Docker 23), curl and sha256sum; every build
# tool runs in a container pinned by digest in Dockerfile.blackstar, so the result does not
# depend on the host.
#
#   ./build.sh                 web checks, image build, Python tests, face models
#   ./build.sh --save          the same, then write blackstar-nvr-<version>.tar.gz (NVR and ntfy images)
#                              for offline installs
#   ./build.sh --no-tests      skip the web and Python tests
#   ./build.sh --no-models     skip the face model download
#   ./build.sh --models-only   only download the face models
#
# Environment: BLACKSTAR_VERSION (default 0.18.3), IMAGE (default blackstar-nvr),
#              MODELS_DIR (default deploy/config/model_cache, copied to the server with deploy/)
set -euo pipefail
cd "$(dirname "$0")"

VERSION="${BLACKSTAR_VERSION:-0.18.3}"
IMAGE="${IMAGE:-blackstar-nvr}"
MODELS_DIR="${MODELS_DIR:-deploy/config/model_cache}"
BUILD=1
TESTS=1
MODELS=1
SAVE=0
for arg in "$@"; do
  case "$arg" in
    --save) SAVE=1 ;;
    --no-tests) TESTS=0 ;;
    --no-models) MODELS=0 ;;
    --models-only) BUILD=0; TESTS=0 ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

# Face models the NVR would otherwise download on its first start. Same URLs and revisions as
# frigate/embeddings/onnx/face_embedding.py and frigate/data_processing/real_time/face.py.
# ArcFace is deliberately not listed: its licence does not allow client installations.
#   file  sha256  url
FACE_MODELS=(
  "facedet/facedet.onnx 321aa5a6afabf7ecc46a3d06bfab2b579dc96eb5c3be7edd365fa04502ad9294 https://github.com/NickM-27/facenet-onnx/releases/download/v1.0/facedet.onnx"
  "facedet/landmarkdet.yaml 70dd8b1657c42d1595d6bd13d97d932877b3bed54a95d3c4733a0f740d1fd66b https://github.com/NickM-27/facenet-onnx/releases/download/v1.0/landmarkdet.yaml"
  "facedet/auraface.onnx a7933ea5330113b01c9b60351d8f4c33003f145d8470ac5f0e52ee2effe25c60 https://huggingface.co/fal/AuraFace-v1/resolve/af6d057c9b0ec4071d4c49c80e3539258798b609/glintr100.onnx"
  "facedet/sface.onnx 0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79 https://huggingface.co/opencv/face_recognition_sface/resolve/3d7082438a6e4551e840c9b2bb60b71e8da4b524/face_recognition_sface_2021dec.onnx"
)

fetch_models() {
  echo "==> Face models -> ${MODELS_DIR}"
  local entry file sum url dest
  for entry in "${FACE_MODELS[@]}"; do
    read -r file sum url <<<"$entry"
    dest="${MODELS_DIR}/${file}"
    if [ -f "$dest" ] && [ "$(sha256sum "$dest" | cut -d' ' -f1)" = "$sum" ]; then
      echo "    ${file}: already present, checksum OK"
      continue
    fi
    mkdir -p "$(dirname "$dest")"
    echo "    ${file}: downloading"
    curl -fL --retry 3 --retry-delay 5 -sS -o "${dest}.part" "$url"
    if [ "$(sha256sum "${dest}.part" | cut -d' ' -f1)" != "$sum" ]; then
      rm -f "${dest}.part"
      echo "    ${file}: checksum mismatch, deleted" >&2
      exit 1
    fi
    mv "${dest}.part" "$dest"
    echo "    ${file}: checksum OK"
  done
}

if [ "$BUILD" = 0 ]; then
  fetch_models
  exit 0
fi

command -v docker >/dev/null || { echo "Docker is not installed" >&2; exit 1; }

# Revision recorded in the image: the git commit, marked -dirty if there are local changes.
REVISION="source"
if git rev-parse --git-dir >/dev/null 2>&1; then
  REVISION="$(git rev-parse --short HEAD)"
  [ -z "$(git status --porcelain --untracked-files=no)" ] || REVISION="${REVISION}-dirty"
fi
TAG="${IMAGE}:${VERSION}"
echo "==> Black Star NVR ${VERSION} (${REVISION}) -> ${TAG}"

export DOCKER_BUILDKIT=1

if [ "$TESTS" = 1 ]; then
  echo "==> Web UI: type check, lint, unit tests"
  docker build -f Dockerfile.blackstar --target web-test .
fi

echo "==> Image build"
docker build -f Dockerfile.blackstar --target blackstar \
  --build-arg BLACKSTAR_VERSION="$VERSION" --build-arg BLACKSTAR_REVISION="$REVISION" \
  -t "$TAG" .

if [ "$TESTS" = 1 ]; then
  echo "==> Python unit tests, inside the image just built"
  # The tests are not shipped in the image; mount them (and the migrations) read-only.
  # pwd -W gives a path Docker Desktop understands when this runs in Git Bash on Windows.
  SRC="$(pwd -W 2>/dev/null || pwd)"
  MSYS_NO_PATHCONV=1 docker run --rm --entrypoint= --workdir=/opt/frigate \
    -v "$SRC/frigate/test:/opt/frigate/frigate/test:ro" \
    -v "$SRC/migrations:/opt/frigate/migrations:ro" \
    "$TAG" python3 -u -m unittest discover -s frigate/test -t . 2>&1 | tee .python-tests.log
  # Fail on an empty run as well as on failures (unittest reports "Ran 0 tests ... OK").
  status="${PIPESTATUS[0]}"
  ran="$(sed -n 's/^Ran \([0-9]*\) test.*/\1/p' .python-tests.log | tail -1)"
  rm -f .python-tests.log
  [ "$status" = 0 ] || { echo "Python tests failed" >&2; exit 1; }
  [ "${ran:-0}" -gt 0 ] || { echo "No Python tests were found" >&2; exit 1; }
fi

[ "$MODELS" = 0 ] || fetch_models

if [ "$SAVE" = 1 ]; then
  OUT="${IMAGE}-${VERSION}.tar.gz"
  echo "==> Writing ${OUT}"
  # ntfy is pinned by digest, and a digest does not survive docker save/load: give it a tag.
  NTFY_REF="$(grep -o 'binwiederhier/ntfy@sha256:[0-9a-f]*' deploy/docker-compose.yml)"
  NTFY_TAG="blackstar-ntfy:${VERSION}"
  docker pull --quiet "$NTFY_REF"
  docker tag "$NTFY_REF" "$NTFY_TAG"
  docker save "$TAG" "$NTFY_TAG" | gzip > "$OUT"
  sha256sum "$OUT" > "${OUT}.sha256"
  ls -lh "$OUT"
fi

echo "==> Done: ${TAG} ($(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$TAG"))"
