// Pure transaction preparation: never signs or broadcasts without a wallet.
export function prepareTransfer({recipient, amount, chainId, balance, fee}) {
  if (typeof recipient !== 'string' || !/^0x[a-fA-F0-9]{40}$/.test(recipient)) throw new Error('Invalid recipient address');
  if (!Number.isSafeInteger(chainId) || chainId <= 0) throw new Error('Invalid chain');
  for (const [name, value] of Object.entries({amount, balance, fee})) {
    if (typeof value !== 'bigint' || value < 0n) throw new Error('Invalid ' + name);
  }
  if (amount === 0n) throw new Error('Amount must be positive');
  if (amount + fee > balance) throw new Error('Insufficient balance including fee');
  return Object.freeze({to: recipient, value: amount, chainId, estimatedFee: fee});
}
