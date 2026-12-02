// Browser-independent client behavior smoke test. No network or real market data.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const nodes = new Map();
function node(selector) {
  if (!nodes.has(selector)) nodes.set(selector, { innerHTML: '', textContent: '', hidden: false, value: '', className: '',
    classList: { add(){}, remove(){}, toggle(){} }, addEventListener(name,fn){this['on'+name]=fn;} });
  return nodes.get(selector);
}
const listeners = {};
const routes = {
  '/api/v1/system/status': { data_mode:'SYNTHETIC', counts:{instruments:1,mappings:1,candles:201}, last_update:null },
  '/api/v1/providers': {providers:[{id:'upstox',status:'UNVERIFIED'}]},
  '/api/v1/technical/scanner': {total:1,records:[{instrument_id:'SYN<&>',timeframe:'1d',close:'100',trend:{'5/20':'BULLISH','50/200':'NEUTRAL'},status:'VALID'}]},
  '/api/v1/technical/opportunities': {total:0,records:[]},
  '/api/v1/data/coverage': {status:'UNVERIFIED'},
  '/api/v1/opportunities': {total:0,records:[]},
  '/api/v1/fundamental/scanner': {total:1,records:[{instrument_id:'SYN1',screen:{verdict:'INSUFFICIENT'},metrics:{roe:{state:'MISSING',value:null}}}]},
  '/api/v1/technical/history': {total:0,records:[]},
  '/api/v1/watchlists': {records:[{name:'Default',instruments:['SYN1']}]},
  '/api/v1/settings': {schema_version:'1',rvol_lookback:20,rvol_threshold:1.5,freshness:{market_seconds:120,fundamentals_days:120},screening:{mode:'strict',roe_percent_gt:15,roce_percent_gt:15,revenue_cagr_percent_gt:10,debt_equity_lt:1,interest_coverage_gt:3}},
};
let lastWrite=null, lastGet=null;
const context = {
  document: { querySelector:node, addEventListener:(name,fn)=>{listeners[name]=fn;} },
  window: { location:{origin:'http://localhost',hash:'#overview'}, addEventListener:(name,fn)=>{listeners['window:'+name]=fn;} },
  fetch: async (url,options={}) => {if(options.method==='PUT'){lastWrite={url,body:JSON.parse(options.body)};return {ok:true,json:async()=>({})};} lastGet=new URL(url); const body=routes[lastGet.pathname];return body?{ok:true,json:async()=>body}:{ok:false,status:404};},
  URL, URLSearchParams, AbortController, setTimeout, clearTimeout, Intl, Date, console, Number, String, Promise
};
context.location=context.window.location;
vm.runInNewContext(await readFile(new URL('./app.js',import.meta.url),'utf8'),context);
const settle=()=>new Promise(resolve=>setTimeout(resolve,30));
await settle();
assert.equal(node('#mode-pill').textContent,'SYNTHETIC DATA');
assert.match(node('#banner').textContent,/not live market observations/);
assert.match(node('#view').innerHTML,/Universe instruments/);
context.location.hash='#technical'; listeners['window:hashchange'](); await settle();
assert.match(node('#view').innerHTML,/SYN&lt;&amp;&gt;/);
assert.doesNotMatch(node('#view').innerHTML,/SYN<&>/);
context.location.hash='#fundamental'; listeners['window:hashchange'](); await settle();
assert.match(node('#view').innerHTML,/INSUFFICIENT/);
assert.match(node('#view').innerHTML,/MISSING/);
routes['/api/v1/system/status'].demonstration_strategy={evaluation_at:'2025-01-01T00:00:00Z'};
node('#replay-toggle').onclick(); await settle();
assert.match(node('#banner').textContent,/SYNTHETIC REPLAY/);
assert.equal(lastGet.searchParams.get('as_of'),'2025-01-01T00:00:00Z');
node('#replay-toggle').onclick(); await settle();
assert.equal(lastGet.searchParams.get('as_of'),null);
context.location.hash='#opportunities'; listeners['window:hashchange'](); await settle();
assert.match(node('#view').innerHTML,/No combined opportunities/);
context.location.hash='#settings'; listeners['window:hashchange'](); await settle();
assert.match(node('#view').innerHTML,/Screening configuration/);
for (const [key,value] of Object.entries({roe_percent_gt:'15',roce_percent_gt:'15',revenue_cagr_percent_gt:'10',debt_equity_lt:'1',interest_coverage_gt:'3',rvol_threshold:'1.5',rvol_lookback:'20',market_seconds:'120',fundamentals_days:'120',mode:'strict'})) node('#setting-'+key).value=value;
for (const key of ['revenue_consistency','earnings_consistency','eps_growth_policy','margin_consistency','reasonable_pe','reasonable_peg','promoter_ownership','institutional_ownership','operating_cash_flow_policy','freshness_max_days']) node('#policy-'+key).value='';
await listeners.click({target:{closest:()=>({dataset:{action:'save-settings'},disabled:false})}});
assert.equal(lastWrite.url,'/api/v1/settings');
assert.equal(lastWrite.body.screening.roe_percent_gt,15);
assert.equal(lastWrite.body.fundamental_policies.reasonable_pe,null);
for (const [key,value] of Object.entries({name:'intraday',mode:'combined',entry:'5m',confirm:'1d',freshness:'120',expiry:'300'})) node('#profile-'+key).value=value;
for (const key of ['enabled','require_crossover','require_long_trend','require_volume']) node('#profile-'+key).checked=true;
node('#profile-fundamental_required').checked=false;
await listeners.click({target:{closest:()=>({dataset:{action:'save-profile'},disabled:false})}});
assert.equal(lastWrite.url,'/api/v1/settings');
assert.equal(lastWrite.body.strategies[0].name,'intraday');
assert.equal(lastWrite.body.strategies[0].confirmation_timeframe,'1d');
assert.equal(lastWrite.body.strategies[0].expiry_seconds,300);
await settle();
routes['/api/v1/settings']={config:{strategies:[{name:'intraday',enabled:true}]}};
context.location.hash='#opportunities'; listeners['window:hashchange'](); await settle();
node('#opportunity-profile').value='intraday';
await listeners.click({target:{closest:()=>({dataset:{action:'apply-profile'},disabled:false})}});await settle();
assert.equal(lastGet.searchParams.get('profile'),'intraday');
routes['/api/v1/settings']={schema_version:'1',rvol_lookback:20,rvol_threshold:1.5,freshness:{market_seconds:120,fundamentals_days:120},screening:{mode:'strict',roe_percent_gt:15,roce_percent_gt:15,revenue_cagr_percent_gt:10,debt_equity_lt:1,interest_coverage_gt:3}};
context.location.hash='#settings'; listeners['window:hashchange'](); await settle();
lastWrite=null;
node('#setting-roe_percent_gt').value='';
await listeners.click({target:{closest:()=>({dataset:{action:'save-settings'},disabled:false})}});
assert.equal(lastWrite,null,'missing thresholds must not be silently converted to zero');
context.location.hash='#watchlists'; listeners['window:hashchange'](); await settle();
assert.match(node('#view').innerHTML,/SYN1/);
node('#watchlist-instruments').value='SYN1, SYN2, SYN1';
await listeners.click({target:{closest:()=>({dataset:{action:'save-watchlist'},disabled:false})}});
assert.equal(lastWrite.url,'/api/v1/watchlists/Default');
assert.deepEqual(Array.from(lastWrite.body.instruments),['SYN1','SYN2']);
delete routes['/api/v1/system/status'];
context.location.hash='#overview'; listeners['window:hashchange'](); await settle();
assert.equal(node('#mode-pill').textContent,'DISCONNECTED');
assert.match(node('#view').innerHTML,/Unable to load data/);
console.log('Frontend smoke checks passed: mode, navigation, escaping, missing values, settings, watchlists and disconnection.');
