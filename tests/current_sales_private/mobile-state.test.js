// Pure shape/format tests only. No actual provider, browser DTO or production data.
const test=require("node:test");
const assert=require("node:assert/strict");
const {classify,rubles,ACTUAL,REHEARSAL}=require("../../frontend/sales-mobile-current.js");
const now=new Date("2001-01-02T09:00:00Z"), observed="2001-01-02T08:55:00+00:00";
const values={turnover:"1234.56",checks:null,discounts:null,channels:[]};
function doc(kind=ACTUAL,freshness="fresh"){
  return {source_kind:kind,restaurant:"fixture-Ю1",days:["2001-01-01","2001-01-02"].map(day=>({
    day,generation:1,observed_at:observed,freshness,
    live:kind===ACTUAL&&freshness==="fresh"?values:null,
    completed_hours:null,last_good:kind===ACTUAL?values:null,
    rehearsal:kind===REHEARSAL?values:null,rehearsal_completed_hours:null}))}
}
test("actual-shaped fresh and stale retain distinction, never invent null money/checks",()=>{
  const fresh=classify(doc(),1,now);
  assert.equal(fresh.state,"fresh");
  assert.equal(fresh.metrics.turnover,"1234.56");assert.equal(fresh.metrics.checks,null);
  assert.equal(rubles(null),"—");assert.equal(rubles("0.00"),"0,00\u00a0₽");
  assert.equal(rubles("1234567890123.45"),"1\u00a0234\u00a0567\u00a0890\u00a0123,45\u00a0₽");
  for(const state of ["stale","refreshing"]){
    const stale=classify(doc(ACTUAL,state),0,now);
    assert.equal(stale.state,"last-good");assert.equal(stale.freshness,state);assert.equal(stale.completed,null);
  }
  const elapsed=classify(doc(),1,new Date("2001-01-02T09:06:00Z"));
  assert.equal(elapsed.state,"last-good");
});
test("synthetic always label only, never actual amounts even when fresh",()=>{
  for(const f of ["fresh","stale","refreshing"]){
    const m=classify(doc(REHEARSAL,f),1,now);
    assert.equal(m.state,"rehearsal");assert.equal(m.metrics,undefined);
    assert.equal(m.completed,undefined);
  }
  const forged=doc(REHEARSAL);forged.days[1].live=values;
  assert.equal(classify(forged,1,now).state,"unavailable");
});
test("missing, mismatched and malformed source fail closed",()=>{
  for(const bad of [null,{},doc("UNKNOWN"),{...doc(),days:[]},
    {...doc(),restaurant:"fixture/foreign"}])assert.equal(classify(bad,1,now).state,"unavailable");
  const future=doc();future.days[1].observed_at="2001-01-02T10:00:00Z";
  assert.equal(classify(future,1,now).state,"unavailable");
  const stale=doc(ACTUAL,"stale");stale.days[0].live=values;
  assert.equal(classify(stale,0,now).state,"unavailable");
  const badMoney=doc();badMoney.days[1].live={...values,turnover:null};
  assert.equal(classify(badMoney,1,now).state,"unavailable");
  const wrongDay=doc();wrongDay.days[0].day="2001-01-03";
  assert.equal(classify(wrongDay,1,now).state,"unavailable");
});
