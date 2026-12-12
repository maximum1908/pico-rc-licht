const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict'),path=require('path'),cp=require('child_process');
(async()=>{
const {parseHTML}=await import('./vendor/linkedom-worker.mjs');
const root=path.join(__dirname,'../pico'),html=fs.readFileSync(path.join(root,'index.html'),'utf8');
const {document,window}=parseHTML(html),$=id=>document.getElementById(id);
const schema=JSON.parse(cp.execFileSync(process.env.PYTHON||'python3',['-c',`import sys,json;sys.path.insert(0,${JSON.stringify(root)});from web_schema import schema;print(json.dumps(schema()))`],{encoding:'utf8'}));
const config=JSON.parse(fs.readFileSync(path.join(root,'config.json'))),saved=structuredClone(config);
const state={config,valid:false,dirty:false,maintenance:false,update_trial:false,channels:[],switches:{roof:{channel:9,position:'no_signal',fallback:false,pwm_percent:0},front:{channel:7,position:'no_signal',fallback:false,pwm_percent:0}},network:{connected:true,ip:'192.168.1.99'},wifi:{profiles:[],networks:[],scanning:false},updates:{installed:'2026.12.11.1',state:'current',message:'Aktuell',busy:false,verified:false,progress:0}};
const calls=[],timers=[];let reloads=0,previewDelay=0;
const fetch=async(url,options={})=>{const data=options.body?JSON.parse(options.body):undefined;calls.push([url,data]);let result,ok=true;
if(url==='/api/schema')result={pages:schema};
else if(url==='/api/config'&&data===undefined)result=state;
else if(url==='/api/config'||url==='/api/brightness'||url==='/api/preview'){
 if(url==='/api/preview'&&previewDelay)await new Promise(r=>setTimeout(r,previewDelay));
 for(const [key,value] of Object.entries(data.expected))if(config[key]!==value){ok=false;result={error:'Konflikt: Wert am Display geändert'};break;}
 if(ok){Object.assign(config,data.changes);if(url==='/api/config')Object.assign(saved,data.changes);state.dirty=JSON.stringify(config)!==JSON.stringify(saved);result=state;}
}else if(url==='/api/wifi/profiles'){
 if(data.action==='save')state.wifi.profiles.push({ssid:data.ssid,secured:!!data.password,priority:state.wifi.profiles.length+1});
 result=state;
}else if(url==='/api/update/install'){state.updates={...state.updates,state:'downloading',busy:true};state.maintenance=true;result=state;}
else result=state;
return {ok,json:async()=>structuredClone(result)};};
// Constraint validation is supplied by the actual browser; this DOM fixture models it.
window.HTMLInputElement.prototype.checkValidity=function(){if(this.type!=='number')return !this.required||this.value!=='';return this.value!==''&&Number.isInteger(+this.value)&&+this.value>=+this.min&&+this.value<=+this.max;};
window.HTMLElement.prototype.reportValidity=function(){return [...this.querySelectorAll('input')].every(e=>e.checkValidity());};
// linkedom select.value is getter-only; browser select.value is writable.
Object.defineProperty(window.HTMLSelectElement.prototype,'value',{get(){return this._value??this.querySelector('option')?.getAttribute('value')??'';},set(v){this._value=String(v);}});
window.HTMLSelectElement.prototype.checkValidity=()=>true;
const context=vm.createContext({document,console,AbortController,fetch,setTimeout,clearTimeout,setInterval:fn=>timers.push(fn),location:{reload(){reloads++;}}});
vm.runInContext(html.match(/<script>([\s\S]*?)<\/script>/)[1],context);
const delay=ms=>new Promise(r=>setTimeout(r,ms)),run=expression=>vm.runInContext(expression,context);
await delay(30);
assert.equal(document.querySelectorAll('#setting-groups details').length,18);
assert.equal(document.querySelectorAll('#setting-groups input,#setting-groups select').length,36);
for(const group of schema)for(const f of group.fields)assert($('setting-'+f.key),f.key);
const edit=(key,value)=>{const input=$('setting-'+key);input.value=String(value);input.dispatchEvent(new window.Event('input'));};
const submit=async()=>{$('form').dispatchEvent(new window.Event('submit',{cancelable:true}));await delay(25);};
// Preview only touches changed maximum; a concurrent roof edit stays untouched.
config.roof_max=65;edit('front_max',40);await delay(300);
assert.equal(config.front_max,40);assert.equal(config.roof_max,65);assert.equal(saved.front_max,25);
assert.deepEqual(calls.filter(c=>c[0]==='/api/preview').at(-1)[1].changes,{front_max:40});
await submit();assert.equal(saved.front_max,40);assert.equal(saved.roof_max,25);
// Display changes to unedited values appear; edits to the same draft cause conflict.
config.kitt_wait_ms=3000;await run('read()');assert.equal($('setting-kitt_wait_ms').value,'3000');
edit('blink_period',700);config.blink_period=900;await run('read()');await submit();
assert.equal(config.blink_period,900);assert($('message').textContent.includes('Konflikt'));
run('dirty.clear()');await run('read()');
edit('kitt_wait_ms',4000);edit('brake_full_pct',75);edit('brake_level',50);await delay(250);
assert.equal(config.kitt_wait_ms,4000);assert.equal(config.brake_full_pct,75);assert.equal(config.brake_level,128);
assert.notEqual(saved.kitt_wait_ms,4000);assert.notEqual(saved.brake_full_pct,75);
await submit();
assert.equal(saved.kitt_wait_ms,4000);assert.equal(saved.brake_full_pct,75);assert.equal(saved.brake_level,128);
// Every display field is live, including dropdowns, timings and LED directions.
const changed={};
for(const group of schema)for(const rule of group.fields){
 const current=Number($('setting-'+rule.key).value);
 const next=rule.options?rule.options.find(([v])=>v!==current)[0]:current<rule.max?current+1:current-1;
 edit(rule.key,next);changed[rule.key]=rule.level?Math.round(next*255/100):next;
}
const savedBefore=structuredClone(saved);await delay(250);
assert.deepEqual(calls.filter(c=>c[0]==='/api/preview').at(-1)[1].changes,changed);
for(const [key,value] of Object.entries(changed))assert.equal(config[key],value,key);
assert.deepEqual(saved,savedBefore);await submit();
// Another field edited during a slow request must also be previewed afterwards.
previewDelay=350;edit('front_max',45);await delay(200);edit('blink_period',800);await delay(950);
assert.equal(config.front_max,45);assert.equal(config.blink_period,800);previewDelay=0;await submit();
// Incomplete numeric input stays local; another valid field still updates.
const beforeInvalid=config.blink_period;edit('blink_period','');edit('police_pattern',0);await delay(250);
assert.equal(config.blink_period,beforeInvalid);assert.equal(config.police_pattern,0);
edit('blink_period',850);await delay(250);assert.equal(config.blink_period,850);await submit();
// Safe DOM rendering of SSIDs, password never echoed after saving.
state.wifi.networks=[{ssid:'<img src=x onerror=alert(1)>',rssi:-40,secure:true}];await run('read()');
assert.equal($('networks').querySelectorAll('img').length,0);
$('ssid').value='home';$('wifi-password').value='test-password';$('wifi-form').dispatchEvent(new window.Event('submit',{cancelable:true}));await delay(25);
assert.equal($('wifi-password').value,'');assert($('profiles').textContent.includes('home'));
assert(!document.body.textContent.includes('test-password'));
// Detection never installs; one explicit confirmation starts matching release.
state.dirty=false;state.updates={installed:'2026.12.11.1',available:'2026.12.12.1',notes:'New',state:'available',message:'Verifiziert',verified:true,busy:false,progress:0};await run('read()');
assert.equal(calls.filter(c=>c[0]==='/api/update/install').length,0);assert(!$('install-update').disabled);assert(!$('install-update').hidden);
await $('install-update').onclick();assert.deepEqual(calls.filter(c=>c[0]==='/api/update/install').at(-1)[1],{release:'2026.12.12.1'});
assert(!$('progress-wrap').hidden);assert($('save').disabled);
state.maintenance=false;state.updates={...state.updates,installed:'2026.12.12.1',busy:false,state:'idle',progress:100};await run('read()');assert.equal(reloads,1);
console.log('PASS: 18 groups / 36 controls, all-field live preview + save, in-flight edits, display conflicts, Wi-Fi XSS/password handling, explicit update confirmation and restart.');
})().catch(error=>{console.error(error);process.exit(1);});
