#!/usr/bin/env bash
# Black Star NVR - set up local vision language models (VLMs) for event descriptions, review
# summaries and the Chat page. Models run in the "ollama" service on this server; camera
# images and questions never leave it. Safe to re-run.
#
#   ./setup-vlm.sh --list                      show the models and their licences
#   ./setup-vlm.sh                             recommended: qwen3-vl:8b for everything
#   ./setup-vlm.sh qwen3-vl:4b qwen3-vl:32b    two models: the first writes descriptions,
#                                              the second answers in the Chat page
set -euo pipefail
cd "$(dirname "$0")"

# name  download  GPU memory  licence  note
CATALOG=(
  "qwen3-vl:8b|6.2 GB|~8 GB|Apache 2.0|Recommended. Good descriptions and chat on a 16 GB GPU."
  "qwen3-vl:4b|3.3 GB|~5 GB|Apache 2.0|Small and fast; for descriptions, or GPUs with little free memory."
  "qwen3-vl:32b|20.9 GB|~24 GB|Apache 2.0|Most capable Qwen; for the Chat page on a 32-48 GB GPU."
  "qwen2.5vl:7b|6.0 GB|~8 GB|Apache 2.0|Previous Qwen generation; use if qwen3-vl misbehaves."
  "mistral-small3.2:24b|15.2 GB|~18 GB|Apache 2.0|Strong reasoning and chat; 24 GB GPU."
  "gemma3:12b|8.2 GB|~10 GB|Gemma Terms of Use|Commercial use allowed under Google's terms and prohibited-use policy; pass the terms on to the client."
)

list_models() {
  printf "%-22s %-9s %-11s %-20s %s\n" "MODEL" "DOWNLOAD" "GPU MEMORY" "LICENCE" "NOTE"
  local entry
  for entry in "${CATALOG[@]}"; do
    IFS='|' read -r name size vram licence note <<<"$entry"
    printf "%-22s %-9s %-11s %-20s %s\n" "$name" "$size" "$vram" "$licence" "$note"
  done
  echo
  echo "Not offered: Llama 3.2 Vision (its licence withholds the vision-model rights from EU users),"
  echo "LLaVA and MiniCPM-V (research or registration-only licences). Any other Ollama model also"
  echo "works if you check its licence: ./setup-vlm.sh <name:tag>"
}

case "${1:-}" in
  -l|--list) list_models; exit 0 ;;
  -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
esac

MODELS=("$@")
[ "${#MODELS[@]}" -gt 0 ] || MODELS=("qwen3-vl:8b")
[ "${#MODELS[@]}" -le 2 ] || { echo "Give one or two models (descriptions, then chat)." >&2; exit 2; }

[ -f .env ] || { echo "Create .env first (cp .env.example .env)" >&2; exit 1; }

# 1. Start the ollama service now and on every later "docker compose up".
if grep -q '^COMPOSE_PROFILES=' .env; then
  current="$(sed -n 's/^COMPOSE_PROFILES=//p' .env | tr -d '\r')"
  case ",${current}," in
    *,vlm,*) ;;
    ,,) sed -i 's/^COMPOSE_PROFILES=.*/COMPOSE_PROFILES=vlm/' .env ;;
    *) sed -i "s/^COMPOSE_PROFILES=.*/COMPOSE_PROFILES=${current},vlm/" .env ;;
  esac
else
  printf '\nCOMPOSE_PROFILES=vlm\n' >> .env
fi
echo "==> Starting the ollama service"
docker compose up -d ollama

for i in $(seq 1 30); do
  docker compose exec -T ollama ollama list >/dev/null 2>&1 && break
  sleep 2
  [ "$i" -lt 30 ] || { echo "ollama did not start; see: docker compose logs ollama" >&2; exit 1; }
done

# 2. Download each model and check that it loads on the GPU.
for model in "${MODELS[@]}"; do
  known=0
  for entry in "${CATALOG[@]}"; do [ "${entry%%|*}" = "$model" ] && known=1; done
  [ "$known" = 1 ] || echo "    note: ${model} is not in the checked list; confirm its licence yourself."
  echo "==> Downloading ${model}"
  docker compose exec -T ollama ollama pull "$model"
  echo "==> Test answer from ${model}"
  docker compose exec -T ollama ollama run "$model" "Reply with the single word: ready" | head -3
done
docker compose exec -T ollama ollama ps

# 3. Show the config to add.
desc="${MODELS[0]}"
chat="${MODELS[1]:-${MODELS[0]}}"
echo
echo "==> Add this to config/config.yml (or Settings -> Generative AI in the web UI):"
echo
if [ "$desc" = "$chat" ]; then
  cat <<EOF
genai:
  local_vlm:
    provider: ollama
    base_url: http://ollama:11434
    model: ${desc}
    roles: [descriptions, chat]

objects:
  genai:
    enabled: true        # describe tracked people and vehicles
review:
  genai:
    enabled: true        # summarise each alert
EOF
else
  cat <<EOF
genai:
  vlm_descriptions:
    provider: ollama
    base_url: http://ollama:11434
    model: ${desc}
    roles: [descriptions]
  vlm_chat:
    provider: ollama
    base_url: http://ollama:11434
    model: ${chat}
    roles: [chat]

objects:
  genai:
    enabled: true        # describe tracked people and vehicles
review:
  genai:
    enabled: true        # summarise each alert
EOF
fi
echo
echo "Then restart the NVR: docker compose restart blackstar-nvr"
