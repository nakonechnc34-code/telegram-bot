import assert from 'node:assert/strict';
import {test} from 'node:test';
import {leaseFrom, seasonalState, START, THEME} from './gate.mjs';
const policy={enabled:true,version:1,theme:THEME,startsAtMs:START,
  serverNowMs:START-1500,validUntilMs:START+58000,endsAtMs:null};
const lease=leaseFrom(policy,300,400);
const info={lease,now:1900,platform:'android-native',page:'login',artReady:true,
  foreground:true,online:true,keyboard:false,viewportWidth:390,fontScale:1};
const state=(patch={})=>seasonalState({...info,...patch});
test('Moscow boundary, no early display after a network delay',()=>{
  assert.equal(new Date(START).toISOString(),'2026-12-19T21:00:00.000Z');
  assert.equal(state({now:1899}),'ordinary');
  assert.equal(state(),'vitrine-gifts');
  assert.equal(state({now:59800}),'ordinary');
});
test('approved surfaces, normal and compact across mobile clients',()=>{
  for(const platform of ['android-native','iphone-pwa']) for(const page of ['login','home']){
    assert.equal(state({platform,page}),'vitrine-gifts');
    assert.equal(state({platform,page,viewportWidth:320,fontScale:1.5}),'vitrine');
    assert.equal(state({platform,page,keyboard:true}),'vitrine');
  }
  for(const page of ['sales','orders','admin','restaurants','profile']){
    assert.equal(state({page}),'ordinary');
  }
  assert.equal(state({platform:'desktop'}),'ordinary');
});
test('fail closed on invalid or outdated policy, missing assets and connectivity',()=>{
  for(const patch of [{enabled:false},{theme:'wrong'},{endsAtMs:'wrong'},{startsAtMs:0},{validUntilMs:START+90000}]){
    assert.equal(leaseFrom({...policy,...patch},300,400),null);
  }
  assert.equal(leaseFrom(policy,300,6000),null);
  for(const patch of [{lease:null},{artReady:false},{online:false},{foreground:false}]){
    assert.equal(state(patch),'ordinary');
  }
  assert.equal(state({foreground:true}),'vitrine-gifts');
});
