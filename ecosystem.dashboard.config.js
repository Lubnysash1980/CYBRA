// Read-only dashboard stack; deliberately excludes unaudited executors.
const path = require("node:path");
const fs = require("node:fs");
const root = path.resolve(__dirname);
const logs = path.join(root, "logs");
fs.mkdirSync(logs, { recursive: true, mode: 0o700 });
module.exports = {
  apps: [{
    name: "cybra-dashboard",
    script: path.join(root, "bin", "cybra_web_server.py"),
    cwd: root,
    interpreter: process.env.CYBRA_PYTHON || "python3",
    env: { CYBRA_ROOT: root, CYBRA_WEB_PORT: process.env.CYBRA_WEB_PORT || "8765" },
    instances: 1,
    exec_mode: "fork",
    autorestart: true,
    min_uptime: "10s",
    max_restarts: 5,
    restart_delay: 5000,
    kill_timeout: 5000,
    out_file: path.join(logs, "dashboard.out.log"),
    error_file: path.join(logs, "dashboard.err.log")
  }]
};
