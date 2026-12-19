const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/properties.js'), 'utf8');
const runtime = {Intl, URL, crypto: {randomUUID: () => 'request-1'}, location: {href: 'https://example.test/budgets/maple/accounts'}};
vm.runInNewContext(source.replaceAll('export function', 'function'), runtime);
const field = (name, value, money = false) => ({name, value, hasAttribute: () => money});
const minor = (value, digits) => Math.round(Number(value) * 10 ** digits);
const make = (action, ...elements) => ({elements, dataset: {propertyForm: action, propertyId:'home-one', accountId:'home-account', currency:'USD', digits:'2'}});
const proposed = form => runtime.proposal(form, 'orchard', 'request-1', minor).parameters;

test('property editor binds the rendered home, account, amount precision, dates and clear intent', () => {
  const edit = make('edit', field('state','or'),field('purchasePrice','12.04',true),field('parcelId',''));
  assert.deepEqual({...proposed(edit)}, {propertyId:'home-one',accountId:'home-account',currency:'USD',budgetId:'orchard',
    requestId:'request-1',state:'OR', purchasePrice:1204,parcelId:null});
  const period = make('period_set', {type:'checkbox',name:'current',checked:true,value:'on'},field('start',''),{name:'end',disabled:true});
  period.dataset.periodId='p1';
  const params = proposed(period);
  assert.equal(params.periodId, 'p1');
  assert.equal(params.current,true);
  assert(!('start' in params || 'end' in params));
  const add = {dataset:{propertyForm:'create'},elements:[field('accountId','unused'),field('purchasePrice','501',true)]};
  add.elements.currency={value:'JPY',selectedOptions:[{dataset:{digits:'0'}}]};
  assert.equal(proposed(add).purchasePrice,501);
  assert(!('propertyId' in proposed(add)));
});

test('property confirmation uses the proposed signed change, including a zero adjustment', () => {
  const preview = {proposed:{currency:'USD',valuations:[{delta:-501,value:15000}]}};
  assert.match(runtime.previewMessage('value',preview,2),/-\$5\.01/);
  preview.proposed.valuations[0].delta=0;
  assert.match(runtime.previewMessage('value',preview,2),/No entry/);
  assert.match(runtime.previewMessage('create',preview,2),/balance stays unchanged/);
  assert.match(runtime.previewMessage('create',{...preview,ledgerPayload:{name:'Maple',balance:5500}},2),/\$55\.00/);
  assert.match(runtime.previewMessage('archive',preview,2),/read-only/);
});

test('unchanged blur does not replace the pending WebKit click target, retries keep their ID and stale tabs cannot submit', async () => {
  const callbacks={}, calls=[], message={dataset:{}}, error={}, context={apiPrefix:'/api',budgetId:'orchard',householdSession:'a'};
  let changes=0, label='Review change', target;
  const submit={focus(){},get textContent(){return label;},set textContent(value){label=value;changes++;}};
  const form=make('edit', field('name','Birch'));
  form.addEventListener=(key,fn)=>callbacks[key]=fn;
  form.querySelector=s=>s.includes('submit')?submit:s.includes('preview')?message:error;
  const panel={isConnected:true,dataset:{revision:'observed',budgetId:'orchard',portfolio:'/budgets/maple/accounts?properties=list'},
    querySelector:s=>s.includes('property-form')?form:null};
  const api=async (path,body)=>{
    calls.push(body);
    if(calls.length===2) throw new Error('Unconfirmed save');
    return {budgetId:'orchard', data:{property:{propertyId:'home-one'}}};
  };
  runtime.initProperties(panel,{api,getContext:()=>context,minorAmount:minor,notify(){},navigate(url){target=url;return true;}});
  callbacks.change();
  assert.equal(changes,0);
  const send=()=>callbacks.submit({preventDefault(){}});
  await send();
  assert.equal(submit.textContent,'Confirm and save');
  await send();
  assert.match(error.textContent,/Unconfirmed/);
  context.householdSession='b';
  await send();
  assert.equal(calls.length,2);
  context.householdSession='a';
  await send();
  assert.equal(calls.length,3);
  assert.deepEqual(calls[1],calls[2]);
  assert.equal(calls[1].revision,'observed');
  assert.equal(target.searchParams.get('properties'),'home-one');
});

test('allocations require a selected posting and preserve line details in minor units', () => {
  const form = make('payment_set',field('amount','12.50',true));
  assert.throws(()=>proposed(form),/Choose a transaction/);
  form.elements.push(field('transactionId','posted'));
  const part=(kind,amount,label)=>({querySelector:selector=>({value:selector.includes('detail')?label:selector.includes('part]')?kind:amount})});
  form.querySelectorAll=()=>[part('principal','12',''),part('fees','0.50','Escrow service')];
  const params=proposed(form);
  assert.equal(params.amount,1250);
  assert.deepEqual(JSON.parse(JSON.stringify(params.lines)),[
    {kind:'principal',amount:1200},{kind:'fees',amount:50,label:'Escrow service'}]);
  const review = {transaction:{date:'2024-09-21',merchant:'Example Lender',account:'Checking',amount:1400},allocation:1250};
  assert.match(runtime.previewMessage('payment_set',{proposed:{currency:'USD'},review},2),/12.50 of .*14.00.*Example Lender/);
});

test('rent clears and disables the project until all rent lines are gone', () => {
  const kinds = [{value:'repair'}, {value:'rent'}];
  const parts = {querySelectorAll: () => kinds};
  const project = {value:'roof', disabled:false};
  runtime.updateProject(parts, project);
  assert.equal(project.value, '');
  assert.equal(project.disabled, true);
  kinds.pop();
  runtime.updateProject(parts, project);
  assert.equal(project.disabled, false);
  project.value='roof';
  runtime.updateProject(parts, project);
  assert.equal(project.value, 'roof');
});

test('a PDF names its exact record and mortgage clearing is explicit',()=>{
  const file = {...field('pdf','fakepath'),files:[{name:'bill.pdf'}]};
  const params=proposed(make('document_attach',field('attachment','disbursement:tax'),file));
  assert.equal(params.target,'disbursement');
  assert.equal(params.targetId,'tax');
  assert.equal(params.filename,'bill.pdf');
  assert.equal(proposed(make('mortgage_set',field('mortgageId',''))).mortgageId,null);
  assert.equal(proposed(make('mortgage_set',field('mortgageId','loan'))).mortgageId,'loan');
});

test('annual forms preserve unknown vs zero, reviewed projects and basis points', () => {
  const inputs = [field('year','2025'),field('rentalIncome','12.34',true),field('land','0',true),
    field('rentalExpenses','',true),{...field('stateRate','4.21'),dataset:{rate:''}}];
  const none = {...field('noImprovements','on'),type:'checkbox',checked:false};
  const project = {...field('improvement','roof'),type:'checkbox',checked:false};
  const form = make('worksheet_set', ...inputs, project, none);
  const draft = proposed(form);
  assert.equal(draft.year,2025);
  assert.equal(draft.land,0);
  assert.equal(draft.stateRate,421);
  assert.equal(draft.rentalIncome,1234);
  assert(!('rentalExpenses' in draft || 'improvements' in draft));
  none.checked = true;
  assert.equal(proposed(form).improvements.length,0);
  project.checked = true;
  assert.throws(() => proposed(form), /Choose projects/);
  none.checked = false;
  assert.equal(proposed(form).improvements[0],'roof');
  const review={year:2025,rental:{result:-1000},basis:{adjusted:null},missing:['one']};
  assert.match(runtime.previewMessage('worksheet_set',{proposed:{currency:'USD'},review},2),/2025.*-\$10\.00.*Unknown.*1 review/);
});

test('sale inputs stay scoped to one rendered account and never request a write', () => {
  const form = make('sale',field('saleDate','2025-12-30'),field('price','250000.25',true),
                    {...field('nonqualifiedGain','82',true),disabled:true},field('payoff',''));
  form.dataset.year='2025';
  assert.deepEqual({...runtime.saleParameters(form,minor)}, {propertyId:'home-one', accountId:'home-account',
    year:2025,saleDate:'2025-12-30',price:25000025});
});
