// TOTP (RFC 6238, SHA-1, 6 digits, 30 s), as an authenticator app computes it, for the real-stack e2e scripts.
// The API accepts each 30-second step once per account (migration 010), so freshCode() gives a step this
// script has not used yet for that account, and waits for one when it must.
const crypto = require('crypto');

function totp(secret, step = Math.floor(Date.now() / 30000)) {
  const alpha = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  let bits = '';
  for (const ch of secret.replace(/=+$/, '').toUpperCase()) bits += alpha.indexOf(ch).toString(2).padStart(5, '0');
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const ctr = Buffer.alloc(8); ctr.writeBigUInt64BE(BigInt(step));
  const mac = crypto.createHmac('sha1', key).update(ctr).digest();
  const o = mac[19] & 15;
  return String((mac.readUInt32BE(o) & 0x7fffffff) % 1e6).padStart(6, '0');
}

const lastStep = {};   // secret -> last step this process sent
async function freshCode(secret) {
  const now = () => Math.floor(Date.now() / 30000);
  const step = Math.max(now(), (lastStep[secret] ?? 0) + 1);
  // one step ahead is accepted too (clock drift, auth.totp_step), so a second sign-in in the same half minute need not wait
  lastStep[secret] = step;      // taken before waiting: two sign-ins of one account at the same time would else get the same code
  while (step > now() + 1) await new Promise((r) => setTimeout(r, 30000 - (Date.now() % 30000) + 300));
  return totp(secret, step);
}

module.exports = { totp, freshCode };
