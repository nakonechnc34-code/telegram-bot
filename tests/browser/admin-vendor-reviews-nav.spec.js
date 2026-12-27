const { test, expect } = require('@playwright/test');
test.use({serviceWorkers:'block'});
for(const scenario of [
  {name:'default disabled',status:404,payload:{error:'unavailable'},allowed:false},
  {name:'generic unrelated success',status:200,payload:{users:[]},allowed:false},
  {name:'explicit owner capability',status:200,payload:{allowed:true},allowed:true},
]) {
  test('reviews admin nav '+scenario.name,async ({page})=>{
    let calls=0;
    await page.route('**/vendor-nav-test.html',route=>route.fulfill({
      contentType:'text/html',
      body:'<script>const PORTAL_ADMIN=true; function isSuperAdmin(){return true}</script><button id="nav-admins"></button><a id="vendor-review-nav" href="/admin/vendor-reviews" style="display:none;">Отзывы и жалобы</a><script src="/admin-vendor-reviews.js"></script>',
    }));
    await page.route('**/api/admin/vendor-reviews/scope',route=>{
      calls++;
      expect(route.request().headers()['x-wokker-portal']).toBe('admin');
      expect(route.request().postDataJSON()).toEqual({});
      return route.fulfill({status:scenario.status,json:scenario.payload});
    });
    await page.goto('/vendor-nav-test.html');
    await expect.poll(()=>calls).toBe(1);
    const link=page.locator('#vendor-review-nav');
    if(scenario.allowed){
      await expect(link).toBeVisible();
      await expect(link).toHaveClass('nav-item');
    }else{
      await expect(link).toBeHidden();
      await expect(page.locator('.nav-item')).toHaveCount(0);
    }
  });
}

test('reviews nav does not probe non-superadmin',async ({page})=>{
  let calls=0;
  await page.route('**/vendor-nav-test.html',route=>route.fulfill({contentType:'text/html',
    body:'<script>const PORTAL_ADMIN=true; function isSuperAdmin(){return false}</script><button id="nav-admins"></button><a id="vendor-review-nav" style="display:none;"></a><script src="/admin-vendor-reviews.js"></script>'}));
  await page.route('**/api/admin/vendor-reviews/scope',route=>{calls++;return route.fulfill({json:{allowed:true}})});
  await page.goto('/vendor-nav-test.html');
  await page.locator('#nav-admins').evaluate(element=>{element.style.display='none'});
  await page.waitForTimeout(100);
  expect(calls).toBe(0);
  await expect(page.locator('#vendor-review-nav')).toBeHidden();
});

test('review settings show the exact shared delivery territory and its editor',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let territory={ready:true,territory_id:'11',name:'Территория А',points:[{key:'alpha',name:'Альфа'},{key:'beta',name:'Бета'}]};
  await page.route('**/vendor-territory-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],observation_delivery_territory:territory,source_ids_verified:{}
  }}));
  await page.goto('/vendor-territory-test.html');
  await expect(page.locator('#delivery-territory')).toHaveText('Территория А · Ресторанов: 2 — Альфа, Бета');
  await expect(page.getByRole('link',{name:'Настроить территорию в рейтингах'})).toHaveAttribute('href','/admin/yandex-ratings');
  territory={ready:false,territory_id:null,name:null,points:[]};
  await page.locator('#refresh').click();
  await expect(page.locator('#delivery-territory')).toContainText('Новые оценки Vendor не отправляются');
});

test('second Vendor territory has separate confirmed controls and never saves primary settings',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let traffic=[],binding=null,available=false;
  await page.route('**/vendor-v2-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],observation_delivery_territory:{ready:true,name:'Территория А',points:[{name:'Альфа'}]},source_ids_verified:{},territories_v2_available:available
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const data=route.request().postDataJSON();traffic.push(data);
    if(data.operation==="save")binding={revision:"separate-revision",territory_id:"12",name:"Территория Б",points:[{name:"Бета"}],valid:true,topic_link:data.topic_link,test_state:"untested",active:false,
      complaint_enabled:true,neutral_enabled:true,praise_enabled:true};
    else if(data.operation==="test")binding={...binding,test_state:"sent"};
    else if(data.operation==="activate")binding={...binding,active:true};
    else if(data.operation==="disable")binding={...binding,active:false};
    return route.fulfill({json:{available,territories:[{id:"12",name:"Территория Б"}],binding}});
  });
  await page.goto('/vendor-v2-test.html');
  await expect(page.locator('#status')).toContainText("Настройки доступны");
  expect(traffic.length).toBe(0);
  await expect(page.locator('#second-territory')).toBeHidden();
  available=true;await page.reload();
  await expect(page.locator('#second-territory')).toBeVisible();
  await expect(page.locator('#delivery-territory')).toContainText('Территория А');
  await page.locator('#second-topic').fill("https://t.me/c/9876543210/9/10");
  await expect(page.locator('#second-save')).toBeDisabled();
  await page.locator('#second-confirm').check();await page.locator('#second-save').click();
  await expect(page.locator('#second-status')).toContainText('Территория Б');
  expect(traffic.at(-1)).toMatchObject({operation:"save",revision:null,territory_id:"12",confirm:true});
  await expect(page.locator('#second-activate')).toBeDisabled();
  await page.locator('#second-confirm').check();await page.locator('#second-test').click();
  await expect(page.locator('#second-status')).toContainText('sent');
  await page.locator('#second-confirm').check();await page.locator('#second-activate').click();
  await expect(page.locator('#second-status')).toContainText('включена');
  await expect(page.locator('#second-topic')).toBeDisabled();
  await page.locator('#second-confirm').check();await page.locator('#second-disable').click();
  await expect(page.locator('#second-status')).toContainText('остановлена');
  await expect(page.locator('#delivery-territory')).toContainText('Территория А');
});

test('periodic Vendor owner health distinguishes stopped and last verified',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let capability=false,calls=0;
  await page.route('**/vendor-periodic-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>{
    if(route.request().postDataJSON().periodic_health===true){
      calls++;
      return route.fulfill({json:{periodic_health:{state:"stopped",reason:"heartbeat_stale",checked_at:"2026-12-26T10:15:00Z",last_success:"2026-12-26T10:00:00Z"}}});
    }
    return route.fulfill({json:{binding:null,points:[],cards:[],source_ids_verified:{},periodic_health_available:capability}});
  });
  await page.goto('/vendor-periodic-test.html');
  await expect(page.locator('#status')).toContainText('Настройки доступны');
  await expect(page.locator('#periodic-health')).toBeHidden();
  expect(calls).toBe(0);
  capability=true;await page.reload();
  await expect(page.locator('#periodic-health')).toBeVisible();
  await page.locator('#periodic-health-refresh').click();
  await expect(page.locator('#periodic-health-result')).toContainText('Сбор остановлен');
  await expect(page.locator('#periodic-health-result')).toContainText('нет свежего сигнала');
  await expect(page.locator('#periodic-health-result')).toContainText('Последнее подтверждённое чтение');
  expect(calls).toBe(1);
});

test('automatic Vendor intake shows pending proof separately from review send',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let capability=false,calls=0;
  await page.route('**/vendor-auto-intake-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>{
    if(route.request().postDataJSON().auto_intake_status===true){
      calls++;
      return route.fulfill({json:{auto_intake_status:{enabled:true,automatic_review_dispatch:false,pending:2,uncertain:0,state:"comment_attestation_pending",last_prepared:"2026-12-26T10:15:00Z",last_acknowledged:null}}});
    }
    return route.fulfill({json:{binding:null,points:[],cards:[],source_ids_verified:{},auto_intake_available:capability}});
  });
  await page.goto('/vendor-auto-intake-test.html');
  await expect(page.locator('#status')).toContainText('Настройки доступны');
  await expect(page.locator('#auto-intake')).toBeHidden();
  expect(calls).toBe(0);
  capability=true;await page.reload();
  await expect(page.locator('#auto-intake')).toBeVisible();
  await page.locator('#auto-intake-refresh').click();
  await expect(page.locator('#auto-intake-result')).toContainText('Нужно подтвердить комментарий');
  await expect(page.locator('#auto-intake-result')).toContainText('Ожидающие: 2');
  await expect(page.locator('#auto-intake-result')).toContainText('Автоматическая отправка отзывов выключена');
  expect(calls).toBe(1);
});

test('reviewed second territory cutover requires fresh owner preview and explicit confirm; never sends',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let traffic=[],active=false,fail=false;
  await page.route('**/vendor-reviewed-cutover.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},territories_v2_available:true
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const data=route.request().postDataJSON();traffic.push(data);
    if(data.operation==="preview_activation"){
      if(fail)return route.fulfill({status:409,json:{error:"conflict"}});
      return route.fulfill({json:{activation_ready:true,decision_digest:"a".repeat(64),visible:87,already_seen:76,
        unseen_current:11,primary:3,secondary:6,current_outside_filter:2,previous_day_baseline:0,sent_preserved:6}});
    }
    if(data.operation==="activate_current"){
      active=true;return route.fulfill({json:{state:"territory_activated_current_staged",primary:3,secondary:6}});
    }
    return route.fulfill({json:{available:true,reviewed_cutover_available:true,territories:[{id:"12",name:"Территория Б"}],
      binding:{revision:"separate-revision",territory_id:"12",name:"Территория Б",points:[{name:"Бета"}],valid:true,
        topic_link:"https://t.me/c/9876543210/9/10",test_state:"sent",active,complaint_enabled:true,neutral_enabled:true,praise_enabled:true}}});
  });
  const external=[];await page.route('**/api/admin/vendor-reviews/dispatch',route=>{external.push("send");return route.abort()});
  await page.goto('/vendor-reviewed-cutover.html');
  await expect(page.locator('#second-cutover-preview')).toBeVisible();
  await expect(page.locator('#second-activate')).toBeHidden();
  await expect(page.locator('#second-cutover-commit')).toBeDisabled();
  await page.locator('#second-confirm').check();
  await expect(page.locator('#second-cutover-commit')).toBeDisabled();
  await page.locator('#second-cutover-preview').click();
  await expect(page.locator('#second-cutover-result')).toContainText('вторая — 6');
  await expect(page.locator('#second-confirm')).not.toBeChecked();
  await expect(page.locator('#second-cutover-commit')).toBeDisabled();
  fail=true;await page.locator('#second-cutover-preview').click();
  await expect(page.locator('#second-cutover-result')).toContainText('Сверка недоступна');
  await page.locator('#second-confirm').check();
  await expect(page.locator('#second-cutover-commit')).toBeDisabled();
  fail=false;await page.locator('#second-cutover-preview').click();
  await expect(page.locator('#second-cutover-result')).toContainText('первая территория — 3');
  await page.locator('#second-confirm').check();await page.locator('#second-cutover-commit').click();
  await expect(page.locator('#second-cutover-result')).toContainText('Сообщения не отправлены');
  await expect(page.locator('#second-status')).toContainText('включена');
  expect(traffic.filter(x=>x.operation==="activate_current")).toEqual([{operation:"activate_current",decision_digest:"a".repeat(64),confirm:true}]);
  expect(external).toEqual([]);
});


test('cutover pending recovery separates reading authorization, proof check and batch send',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let traffic=[];
  await page.route('**/vendor-cutover-recovery.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},cutover_recovery_available:true,cutover_recovery_send_allowed:true
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const d=route.request().postDataJSON();traffic.push(d);
    if(d.operation==="recovery_preview")return route.fulfill({json:{ready:true,pending:2,primary:1,secondary:1,decision_digest:"a".repeat(64)}});
    if(d.operation==="recovery_authorize")return route.fulfill({json:{receipt:"00000000-0000-0000-0000-000000000001",manifest:{until:"2026-12-26T14:00:00Z"},manifest_json:"{}"}});
    if(d.operation==="recovery_check")return route.fulfill({json:{ready:true,pending:2,primary:1,secondary:1,visible:1,absent:1,decision_digest:"b".repeat(64)}});
    if(d.operation==="recovery_send")return route.fulfill({json:{state:"sent",sent:2}});
    throw Error("unexpected");
  });
  await page.goto('/vendor-cutover-recovery.html');
  await expect(page.locator('#cutover-recovery')).toBeVisible();
  expect(traffic).toHaveLength(0);
  await expect(page.locator('#cutover-recovery-authorize')).toBeDisabled();
  await page.locator('#cutover-recovery-preview').click();
  await expect(page.locator('#cutover-recovery-status')).toContainText('Сообщения не отправлены');
  await expect(page.locator('#cutover-recovery-authorize')).toBeDisabled();
  await page.locator('#cutover-recovery-read-confirm').check();
  await page.locator('#cutover-recovery-authorize').click();
  await expect(page.locator('#cutover-recovery-status')).toContainText('Чтение разрешено');
  await expect(page.locator('#cutover-recovery-send')).toBeDisabled();
  await page.locator('#cutover-recovery-check').click();
  await expect(page.locator('#cutover-recovery-status')).toContainText('Данные сверены, сообщений нет');
  await expect(page.locator('#cutover-recovery-send')).toBeDisabled();
  await page.locator('#cutover-recovery-send-confirm').check();
  await page.locator('#cutover-recovery-send').click();
  await expect(page.locator('#cutover-recovery-status')).toHaveText('Подтверждена отправка: 2.');
  expect(traffic.map(x=>x.operation)).toEqual(["recovery_preview","recovery_authorize","recovery_check","recovery_send"]);
  expect(traffic.at(-1)).toMatchObject({decision_digest:"b".repeat(64),confirm:true});
});


test('quarantine keeps unknown and bounded delivery stops at first failure',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let traffic=[];
  await page.route('**/vendor-quarantine.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},cutover_recovery_available:true,cutover_recovery_send_allowed:true,cutover_quarantine_available:true
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const d=route.request().postDataJSON();traffic.push(d);
    if(d.operation==="recovery_quarantine_preview")return route.fulfill({json:{ready:true,uncertain:1,decision_digest:"c".repeat(64)}});
    if(d.operation==="recovery_quarantine_commit")return route.fulfill({json:{state:"quarantined_no_retry",uncertain:1}});
    if(d.operation==="recovery_check")return route.fulfill({json:{ready:true,origin:"auto_current",pending:3,primary:1,secondary:2,visible:1,absent:2,decision_digest:"b".repeat(64)}});
    if(d.operation==="recovery_send")return route.fulfill({json:{state:"continue",sent:1}});
    if(d.operation==="recovery_continue")return route.fulfill({status:409,json:{error:"conflict"}});
    throw Error("unexpected");
  });
  await page.goto('/vendor-quarantine.html');
  await expect(page.locator('#cutover-quarantine')).toBeVisible();
  expect(traffic).toHaveLength(0);
  await page.locator('#quarantine-preview').click();
  await expect(page.locator('#quarantine-status')).toContainText('Неопределённых попыток: 1');
  await expect(page.locator('#quarantine-commit')).toBeDisabled();
  await page.locator('#quarantine-confirm').check();
  await page.locator('#quarantine-commit').click();
  await expect(page.locator('#quarantine-status')).toContainText('Доставка не подтверждена');
  await page.locator('#cutover-recovery-receipt').fill("00000000-0000-0000-0000-000000000001");
  await page.locator('#cutover-recovery-check').click();
  await expect(page.locator('#cutover-recovery-status')).toContainText('Текущий пропуск между подготовкой и передачей');
  await expect(page.locator('#cutover-recovery-status')).toContainText('Данные сверены, сообщений нет');
  await page.locator('#cutover-recovery-send-confirm').check();
  await page.locator('#cutover-recovery-send').click();
  await expect(page.locator('#cutover-recovery-status')).toContainText('Подтверждено в этой операции: 1');
  await expect(page.locator('#cutover-recovery-send')).toBeDisabled();
  expect(traffic.map(x=>x.operation)).toEqual(["recovery_quarantine_preview","recovery_quarantine_commit","recovery_check","recovery_send","recovery_continue"]);
  expect(traffic.at(-1)).toMatchObject({decision_digest:"b".repeat(64),confirm:true});
});

test('recovery read diagnostics distinguish preinsert rejection, unknown commit and committed mailbox',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let traffic=[],outcome=0;
  await page.route('**/vendor-recovery-diagnostics.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},cutover_recovery_available:true,cutover_recovery_send_allowed:false
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const d=route.request().postDataJSON();traffic.push(d.operation);
    if(d.operation==="recovery_preview")return route.fulfill({json:{ready:true,pending:14,primary:4,secondary:10,decision_digest:"a".repeat(64)}});
    if(d.operation!=="recovery_authorize")throw Error("unexpected operation");
    if(outcome===0)return route.fulfill({status:409,json:{error:"recovery_source_not_ready",receipt_created_by_attempt:false}});
    if(outcome===1)return route.fulfill({status:409,json:{error:"recovery_decision_changed",receipt_created_by_attempt:false}});
    if(outcome===2)return route.fulfill({status:503,json:{error:"database_unavailable"}});
    if(outcome===3)return route.fulfill({status:409,json:{error:"recovery_source_not_ready"}});
    return route.fulfill({json:{receipt:"00000000-0000-0000-0000-000000000001",until:"2026-12-26T14:00:00Z",manifest_transfer:"unconfirmed"}});
  });
  await page.goto('/vendor-recovery-diagnostics.html');
  await expect(page.locator('#cutover-recovery')).toBeVisible();
  const messages=["Нет свежего подтверждённого снимка источника","Снимок или условия сверки изменились",
    "Создание квитанции не подтверждено","Создание квитанции не подтверждено","Квитанция создана; передача не подтверждена"];
  for(outcome=0;outcome<messages.length;outcome++){
    await page.locator('#cutover-recovery-preview').click();
    await expect(page.locator('#cutover-recovery-status')).toContainText('Сообщения не отправлены');
    await page.locator('#cutover-recovery-read-confirm').check();
    await page.locator('#cutover-recovery-authorize').click();
    await expect(page.locator('#cutover-recovery-status')).toContainText(messages[outcome]);
    await expect(page.locator('#cutover-recovery-authorize')).toBeDisabled();
    await expect(page.locator('#cutover-recovery-send')).toBeDisabled();
    if(outcome<4)await expect(page.locator('#cutover-recovery-receipt')).toHaveValue("");
    else await expect(page.locator('#cutover-recovery-receipt')).toHaveValue("00000000-0000-0000-0000-000000000001");
  }
  expect(traffic).toEqual(Array.from({length:5},()=>["recovery_preview","recovery_authorize"]).flat());
});


test('owner proof check distinguishes transport and exact DB proof conflicts without send',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let traffic=[],outcome=0;
  await page.route('**/vendor-recovery-proof-diagnostics.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},cutover_recovery_available:true,cutover_recovery_send_allowed:true
  }}));
  const reasons=["recovery_check_snapshot_unavailable","recovery_check_proof_unavailable","recovery_check_receipt_mismatch","recovery_check_proof_mismatch","unknown"];
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const d=route.request().postDataJSON();traffic.push(d.operation);
    if(d.operation!=="recovery_check")throw Error("unexpected operation");
    if(outcome<reasons.length)return route.fulfill({status:409,json:{error:reasons[outcome],check_completed:false}});
    return route.fulfill({json:{ready:true,pending:14,primary:4,secondary:10,visible:7,absent:7,decision_digest:"b".repeat(64)}});
  });
  await page.goto('/vendor-recovery-proof-diagnostics.html');
  await expect(page.locator('#cutover-recovery')).toBeVisible();
  await page.locator('#cutover-recovery-receipt').fill("00000000-0000-0000-0000-000000000001");
  const messages=["Свежий снимок источника сейчас недоступен","Защищённое доказательство комментариев недоступно",
    "Квитанция не совпадает","Доказательство не совпадает","Сверка комментариев не подтверждена","Данные сверены, сообщений нет"];
  for(outcome=0;outcome<messages.length;outcome++){
    await page.locator('#cutover-recovery-check').click();
    await expect(page.locator('#cutover-recovery-status')).toContainText(messages[outcome]);
    await expect(page.locator('#cutover-recovery-send')).toBeDisabled();
    await expect(page.locator('#cutover-recovery-send-confirm')).not.toBeChecked();
  }
  expect(traffic).toEqual(Array(6).fill("recovery_check"));
});


test('owner explicitly closes the exact prior batch without any send',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  const traffic=[],receipt="00000000-0000-0000-0000-000000000001";
  let gate=false;
  await page.route('**/vendor-dispose.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},cutover_dispose_available:gate
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const d=route.request().postDataJSON();traffic.push(d);
    if(d.operation==="recovery_dispose_preview")return route.fulfill({json:{ready:true,pending:14,primary:4,secondary:10,day:"2026-12-26",decision_digest:"d".repeat(64)}});
    if(d.operation==="recovery_dispose_commit")return route.fulfill({json:{state:"closed_without_send",closed:14}});
    throw Error("unexpected");
  });
  await page.goto('/vendor-dispose.html');
  await expect(page.locator('#cutover-dispose')).toBeHidden();
  gate=true;await page.reload();
  await expect(page.locator('#cutover-dispose')).toBeVisible();
  expect(traffic).toHaveLength(0);
  await page.locator('#dispose-receipt').fill(receipt);
  await page.locator('#dispose-preview').click();
  await expect(page.locator('#dispose-status')).toContainText('Ожидающие: 14');
  await expect(page.locator('#dispose-commit')).toBeDisabled();
  await page.locator('#dispose-confirm').check();
  await page.locator('#dispose-commit').click();
  await expect(page.locator('#dispose-status')).toContainText('Закрыто без отправки: 14');
  expect(traffic).toEqual([{operation:"recovery_dispose_preview",receipt},{operation:"recovery_dispose_commit",receipt,decision_digest:"d".repeat(64),confirm:true}]);
  await expect(page.locator('#dispose-commit')).toBeDisabled();
});


test('new-day queue preserves unseen observations with explicit confirmation, no send',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  const traffic=[];let count=0;
  await page.route('**/vendor-rollover-queue.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},rollover_queue_available:true
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const d=route.request().postDataJSON();traffic.push(d);
    if(d.operation==="preview_rollover_queue")return route.fulfill({json:{ready:count>0,pending:count,primary:count?1:0,secondary:count?1:0,day:"2026-12-27",decision_digest:"e".repeat(64)}});
    if(d.operation==="commit_rollover_queue")return route.fulfill({json:{state:"new_day_staged_without_send",pending:2,primary:1,secondary:1}});
    throw Error("unexpected");
  });
  await page.goto('/vendor-rollover-queue.html');
  await expect(page.locator('#rollover-queue')).toBeVisible();
  expect(traffic).toHaveLength(0);
  await page.locator('#rollover-queue-preview').click();
  await expect(page.locator('#rollover-queue-status')).toContainText('Новых подходящих наблюдений нет');
  await page.locator('#rollover-queue-confirm').check();
  await expect(page.locator('#rollover-queue-commit')).toBeDisabled();
  count=2;await page.locator('#rollover-queue-preview').click();
  await expect(page.locator('#rollover-queue-status')).toContainText('Новые наблюдения: 2');
  await expect(page.locator('#rollover-queue-commit')).toBeDisabled();
  await page.locator('#rollover-queue-confirm').check();
  await page.locator('#rollover-queue-commit').click();
  await expect(page.locator('#rollover-queue-status')).toContainText('Сохранено ожидающими: 2');
  expect(traffic).toEqual([{operation:"preview_rollover_queue"},{operation:"preview_rollover_queue"},{operation:"commit_rollover_queue",decision_digest:"e".repeat(64),confirm:true}]);
  await expect(page.locator('#rollover-queue-commit')).toBeDisabled();
});


test('active automatic rollover protection blocks silent baseline of new current orders',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let eligible=2;
  await page.route('**/vendor-continuous-rollover.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>{
    const d=route.request().postDataJSON();
    if(d.rollover_preview)return route.fulfill({json:{rollover_preview:{
      rollover_ready:true,day_transition:true,previous_day:"2026-12-26",snapshot_day:"2026-12-27",
      unseen_current:eligible,unseen_current_potentially_eligible:eligible,decision_digest:"a".repeat(64)
    }}});
    return route.fulfill({json:{binding:null,points:[],cards:[],source_ids_verified:{},
      rollover_queue_available:false,rollover_protect_current:true}});
  });
  await page.goto('/vendor-continuous-rollover.html');
  await page.locator('#rollover-preview').click();
  await expect(page.locator('#rollover-result')).toContainText('Принять тихую базу: нельзя');
  await page.locator('#rollover-confirm').check();
  await expect(page.locator('#rollover-commit')).toBeDisabled();
  eligible=0;await page.locator('#rollover-preview').click();
  await expect(page.locator('#rollover-result')).toContainText('Принять тихую базу: можно');
  await page.locator('#rollover-confirm').check();
  await expect(page.locator('#rollover-commit')).toBeEnabled();
});


for(const growth of [0,2])test('starting cutoff binds exact anchor and preserves '+growth+' new cards without sending',async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let matches=false;const traffic=[],anchor="f".repeat(64),at="2026-12-26T21:52:03+00:00";
  await page.route('**/vendor-starting-baseline.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},starting_baseline_available:true,rollover_protect_current:true
  }}));
  await page.route('**/api/admin/vendor-reviews/territories',route=>{
    const d=route.request().postDataJSON();traffic.push(d);
    if(d.operation==="preview_start_baseline")return route.fulfill({json:{ready:matches,anchor_matches:matches,visible:matches?75+growth:76,approved_count:75,approved_set_sha256:anchor,pending_new:matches?growth:0,closed_without_send:0,
      unseen:matches?57:58,already_seen:18,group_only_changed:18,rating_or_restaurant_changed:0,sent_preserved:7,
      suppressed_preserved:14,quarantined_preserved:1,first_observed_at:at,first_snapshot_sha256:"a".repeat(64),
      set_sha256:matches&&!growth?anchor:"b".repeat(64),decision_digest:"d".repeat(64)}});
    if(d.operation==="commit_start_baseline")return route.fulfill({json:{state:"starting_baseline_without_send",visible:75+growth,pending_new:growth,cutoff_at:"2026-12-26T21:57:04+00:00"}});
    throw Error("unexpected");
  });
  await page.goto('/vendor-starting-baseline.html');
  await expect(page.locator('#starting-baseline')).toBeVisible();
  await expect(page.locator('#starting-baseline-preview')).toBeDisabled();
  await page.locator('#starting-baseline-approved-count').fill('75');
  await page.locator('#starting-baseline-approved-set').fill(anchor);
  await page.locator('#starting-baseline-preview').click();
  await expect(page.locator('#starting-baseline-status')).toContainText('Видимых оценок: 76');
  await expect(page.locator('#starting-baseline-status')).toContainText('список отличается от согласованной базы');
  await page.locator('#starting-baseline-confirm').check();
  await expect(page.locator('#starting-baseline-commit')).toBeDisabled();
  matches=true;await page.locator('#starting-baseline-preview').click();
  await expect(page.locator('#starting-baseline-status')).toContainText('Видимых оценок: '+(75+growth));
  await expect(page.locator('#starting-baseline-status')).toContainText('изменена только группа даты: 18');
  await expect(page.locator('#starting-baseline-commit')).toBeDisabled();
  await page.locator('#starting-baseline-confirm').check();
  await page.locator('#starting-baseline-commit').click();
  await expect(page.locator('#starting-baseline-status')).toContainText(growth?'Тихая база: 75 · новых в очереди без отправки: 2':'Зафиксировано без отправки: 75');
  expect(traffic).toEqual([{operation:"preview_start_baseline",expected_count:75,set_sha256:anchor},
    {operation:"preview_start_baseline",expected_count:75,set_sha256:anchor},
    {operation:"commit_start_baseline",decision_digest:"d".repeat(64),first_observed_at:at,first_snapshot_sha256:"a".repeat(64),set_sha256:anchor,expected_count:75,confirm:true}]);
  await expect(page.locator('#starting-baseline-commit')).toBeDisabled();
});


for(const width of [1440,390])test('owner V1 attention read-only '+width,async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  const root=path.join(__dirname,'../../routes/vendor_v1_exception_assets');
  await page.setViewportSize({width,height:900});
  let fail=false,calls=0;
  await page.route('**/admin/vendor-exceptions',r=>r.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(root,'index.html'),'utf8')}));
  await page.route('**/admin/vendor-exceptions.css',r=>r.fulfill({contentType:'text/css',body:fs.readFileSync(path.join(root,'page.css'),'utf8')}));
  await page.route('**/admin/vendor-exceptions.js',r=>r.fulfill({contentType:'application/javascript',body:fs.readFileSync(path.join(root,'page.js'),'utf8')}));
  const lanes=[{route_key:'primary',pending_unclaimed:1,attempted:1,unconfirmed:0,unqualified_witness:0,inconsistent:0},{route_key:'secondary',pending_unclaimed:1,attempted:0,unconfirmed:0,unqualified_witness:0,inconsistent:0}];
  const rows=[{restaurant_key:'Тестовая точка А',rating:5,route_key:'primary',state:'attempted',reason:'owner_hold_unknown',first_seen:'2026-12-27T18:00:00Z',manual_claim_allowed:false,never_retry:true},{restaurant_key:'Тестовая точка Б',rating:3,route_key:'primary',state:'pending_unclaimed',reason:'date_not_current',first_seen:'2026-12-27T18:00:00Z',manual_claim_allowed:false,never_retry:false},{restaurant_key:'Тестовая точка В',rating:4,route_key:'secondary',state:'pending_unclaimed',reason:'comment_proof_unverified',first_seen:'2026-12-27T18:00:00Z',manual_claim_allowed:false,never_retry:false}];
  await page.route('**/api/admin/vendor-exceptions/read',r=>{
    calls++;
    const req=r.request().postDataJSON();expect(Object.keys(req).sort()).toEqual(['limit','route','state']);
    const selected=rows.filter(x=>!req.route||x.route_key===req.route).filter(x=>!req.state||x.state===req.state||(req.state==='unknown_result'&&x.state==='attempted'));
    return fail?r.fulfill({status:503,json:{error:'database_unavailable'}}):r.fulfill({json:{staged_read_only:true,manual_claim_allowed:false,short_order_available:false,source_permission_active:false,outside_scope_count:1,total:selected.length,truncated:false,lanes,rows:selected}});
  });
  await page.goto('/admin/vendor-exceptions');
  await expect(page.locator('#total-count')).toHaveText('3');
  await expect(page.getByRole('button',{name:/Доказательства V2/})).toBeDisabled();
  await expect(page.getByText('Остановлена владельцем; результат неизвестен')).toBeVisible();
  await expect(page.getByText('Номер не подтверждён').first()).toBeVisible();
  await page.getByRole('button',{name:'Посмотреть'}).first().click();
  await expect(page.getByText('Повтор запрещён.',{exact:false}).last()).toBeVisible();
  await expect(page.getByRole('button',{name:/Отправить/})).toHaveCount(0);
  await page.locator('#close').click();
  await page.locator('#route-filter').selectOption('secondary');
  await expect(page.locator('#rows tr')).toHaveCount(1);
  await expect(page.getByText('Тестовая точка В')).toBeVisible();
  fail=true;await page.locator('#refresh').click();
  await expect(page.locator('#total-count')).toHaveText('—');
  expect(calls).toBe(3);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});


for(const width of [1440,390])test('owner Vendor panel attention link only on explicit capability '+width,async ({page})=>{
  const fs=require('node:fs'),path=require('node:path');
  let capability=false;
  await page.setViewportSize({width,height:900});
  await page.route('**/vendor-attention-nav-test.html',route=>route.fulfill({
    contentType:'text/html',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.html'),'utf8')
  }));
  await page.route('**/admin-vendor-reviews.js*',route=>route.fulfill({
    contentType:'application/javascript',body:fs.readFileSync(path.join(__dirname,'../../frontend/admin-vendor-reviews.js'),'utf8')
  }));
  await page.route('**/api/admin/vendor-reviews/read',route=>route.fulfill({json:{
    binding:null,points:[],cards:[],source_ids_verified:{},exception_view_available:capability
  }}));
  await page.goto('/vendor-attention-nav-test.html');
  const link=page.locator('#exception-view-link a');
  await expect(link).toBeHidden();
  capability=true;await page.locator('#refresh').click();
  await expect(link).toBeVisible();
  await expect(link).toHaveAttribute('href','/admin/vendor-exceptions');
  capability=false;await page.locator('#refresh').click();
  await expect(link).toBeHidden();
});
