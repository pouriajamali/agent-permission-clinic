import { readFileSync } from 'node:fs';
import { importJWK, exportJWK } from '../vendor/g6/node_modules/jose/dist/webapi/index.js';
import { verifyReceipt } from '../vendor/g6/src/profile.mjs';
import { fixtureSigner, credentialFixture, expectedFixture, NOW } from '../vendor/g6/src/fixtures.mjs';
const x = JSON.parse(readFileSync(0, 'utf8'));
if (x.mode === 'fixture') {
  const signer = await fixtureSigner(); const c = credentialFixture();
  const s = c.credentialSubject.serviceReceipt;
  s.requestId = x.requestId; c.credentialSubject.id = x.requestId;
  s.charge = {asset:'LAB',unit:'minor-scale2',amount:String(x.amount)};
  s.quote = {id:'quote-A',...s.charge}; s.nonce = x.nonce ?? x.requestId;
  const token = await signer.sign(c);
  console.log(JSON.stringify({token,expected:expectedFixture(c),now:NOW,claim:'output-binding',outputBase64:Buffer.from('HELLO').toString('base64'),trustedKeys:[{...signer.trustedKeys[0],publicKey:await exportJWK(signer.publicKey)}]}));
} else {
  const trustedKeys = await Promise.all(x.trustedKeys.map(async k => ({...k,publicKey:await importJWK(k.publicKey,'EdDSA')})));
  console.log(JSON.stringify(await verifyReceipt({...x,trustedKeys,outputBytes:Buffer.from(x.outputBase64,'base64')})));
}
