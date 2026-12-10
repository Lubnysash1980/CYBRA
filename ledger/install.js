let pendingInstall = null;
const install = document.getElementById('install');
const status = document.getElementById('status');
window.addEventListener('beforeinstallprompt', event => {
  event.preventDefault(); pendingInstall = event; install.hidden = false;
});
install.addEventListener('click', async () => {
  if (!pendingInstall) { status.textContent = 'Скористайтеся меню браузера: Додати на головний екран.'; return; }
  const prompt = pendingInstall; pendingInstall = null; install.hidden = true;
  await prompt.prompt();
  const choice = await prompt.userChoice;
  status.textContent = choice.outcome === 'accepted' ? 'Запит встановлення прийнято.' : 'Встановлення скасовано.';
});
window.addEventListener('appinstalled', () => { status.textContent = 'Ledger встановлено.'; install.hidden = true; });
