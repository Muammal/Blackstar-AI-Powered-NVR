This is the Black Star NVR web frontend, which connects to the Python backend and provides the user interface.

# Web Development

## Installing Web Dependencies Via NPM

Within `/web`, run:

```bash
npm install
```

## Running development frontend

Within `/web`, run:

```bash
PROXY_HOST=<ip_address:port> npm run dev
```

The Proxy Host can point to your existing Frigate instance. Otherwise defaults to `localhost:5000` if running Frigate on the same machine.

## Extensions
Install these IDE extensions for an improved development experience:
- eslint
