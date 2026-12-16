// Controller only: existing cybra-hub-verify executes all mapped checks.
module.exports = {apps:[{
  name:'cybra-actions-autopatch',
  cwd:__dirname,
  script:'ops/cybra-actions-autopatch.sh',
  args:'--loop',
  interpreter:'bash',
  instances:1,
  autorestart:true,
  stop_exit_codes:[75],
  restart_delay:10000
}]};
