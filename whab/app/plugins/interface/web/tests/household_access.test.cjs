const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/household-access.js'), 'utf8');
const ready = import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

test('WebAuthn JSON options restore every binary field for Safari and Chrome', async () => {
  const {publicKeyOptions} = await ready;
  const input = {challenge:'-_8', user:{id:'AQI', name:'Pine'}, allowCredentials:[{id:'_w',type:'public-key'}],
    excludeCredentials:[{id:'AA'}], userVerification:'required', rpId:'example.test'};
  const result = publicKeyOptions(input);
  assert.deepEqual([...result.challenge], [251, 255]);
  assert.deepEqual([...result.user.id], [1,2]);
  assert.deepEqual([...result.allowCredentials[0].id], [255]);
  assert.deepEqual([...result.excludeCredentials[0].id], [0]);
  assert.equal(result.userVerification,'required');
  assert.equal(input.user.id,'AQI');
  assert.equal(publicKeyOptions({challenge:'AQ'}).allowCredentials, undefined);
});

test('only public assertion or attestation fields go back to the same origin', async () => {
  const {publicKeyReply} = await ready;
  const bytes = Uint8Array.of(251,255).buffer;
  const common = {id:'-_8', type:'public-key', rawId:bytes};
  assert.deepEqual(publicKeyReply({...common,response:{clientDataJSON:bytes,authenticatorData:bytes,
    signature:bytes,userHandle:null,extra:'not returned'}}), {...common,rawId:'-_8',
    response:{clientDataJSON:'-_8',authenticatorData:'-_8',signature:'-_8'}});
  assert.deepEqual(publicKeyReply({...common,response:{clientDataJSON:bytes,attestationObject:bytes}}).response,
    {clientDataJSON:'-_8',attestationObject:'-_8'});
});
