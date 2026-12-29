const {test,expect}=require('@playwright/test');
const {join}=require('node:path');
const preview=process.env.PROCUREMENT_PREVIEW_DIR;

async function login(page,login){
  await page.goto('/orders');
  await page.getByLabel('Логин').fill(login);
  await page.getByLabel('Пароль').fill('order-ci-only');
  await page.getByRole('button',{name:'Войти',exact:true}).click();
}
async function chooseSuppliers(page){
  const advanced=page.locator('.order-work-more');
  const suppliers=page.getByRole('button',{name:'Поставщики',exact:true});
  await expect.poll(async()=>await advanced.isVisible()||await suppliers.isVisible()).toBe(true);
  if(await advanced.isVisible()&&!await advanced.evaluate(el=>el.open))await advanced.locator('summary').click();
  await suppliers.click();
}
async function chooseOrder(page,supplier,{restaurant,date,capture=false}={}){
  await page.getByRole('button',{name:'Создать заказ',exact:true}).click();
  const picker=page.getByRole('dialog',{name:'Новый заказ'});
  const usesTouchPortal=await page.locator('body').evaluate(body=>body.classList.contains('mobile-shift-shell'));
  if(restaurant&&usesTouchPortal){
    const select=page.getByRole('dialog',{name:'Выбрать ресторан'});
    await expect(select).toBeVisible();
    const entries=select.locator('.mobile-shift-restaurant-list button');
    await expect(entries).toHaveCount(2);
    expect((await entries.allTextContents()).sort()).toEqual(['Тест Арбат','Тест Сокол']);
    await expect(select.getByRole('combobox',{name:'Поставщик'})).toHaveCount(0);
    await select.getByRole('button',{name:restaurant,exact:true}).click();
    await expect(picker.locator('.mobile-shift-place')).toContainText(restaurant);
  }
  await expect(picker).toBeVisible();
  await expect(page.getByRole('heading',{name:'Позиции заказа'})).toHaveCount(0);
  const restaurantField=picker.getByRole('combobox',{name:'Ресторан',exact:true});
  if(restaurant&&!usesTouchPortal){
    await expect(restaurantField.locator('option')).toHaveCount(2);
    await restaurantField.selectOption({label:restaurant});
  }else await expect(restaurantField).toHaveCount(0);
  if(date)await picker.getByLabel('Дата поставки').fill(date);
  const supplierField=picker.getByRole('combobox',{name:'Поставщик',exact:true});
  await expect(supplierField).toBeEnabled();
  await expect(picker.getByRole('button',{name:usesTouchPortal?'Открыть бланк':'Создать',exact:true})).toBeDisabled();
  await supplierField.selectOption({label:supplier});
  if(preview&&capture)await page.screenshot({path:join(preview,'wokker-orders-shift-chooser.png'),fullPage:true});
  await picker.getByRole('button',{name:usesTouchPortal?'Открыть бланк':'Создать',exact:true}).click();
  await expect(picker).not.toBeVisible();
  await expect(page.getByRole('heading',{name:'Позиции заказа'})).toBeVisible();
}

test('real desktop and mobile order workflow',async({browser,page})=>{
  page.on('dialog',d=>d.accept());
  await login(page,'ord01');
  await chooseSuppliers(page);
  await page.getByText('+ Добавить компанию',{exact:true}).click();
  await page.getByText('Создать поставщика вручную',{exact:true}).click();
  await page.getByLabel('Название',{exact:true}).fill('Пилот продукты');
  await page.getByLabel('Бланк:').fill('RICE | Рис жасмин | кг');
  await page.getByRole('button',{name:'Создать поставщика'}).click();
  await expect(page.getByRole('status')).toHaveText('Поставщик и бланк созданы.');
  await page.getByText('Доступ поставщика',{exact:true}).click();
  await page.getByLabel('Для кого выдаётся ключ').fill('Тестовый контакт');
  await page.getByRole('button',{name:'Выдать ключ'}).click();
  const key=page.locator('.download-key');
  await expect(key).toHaveText(/^order_/);
  const supplierKey=await key.textContent();
  const supplier=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  await supplier.goto('/orders');
  await supplier.getByRole('button',{name:'Поставщик',exact:true}).click();
  await supplier.getByLabel('Ключ доступа').fill(supplierKey);
  await supplier.getByRole('button',{name:'Открыть заказы'}).click();
  await expect(supplier.getByText('На эту дату утверждённых заказов пока нет.')).toBeVisible();

  for(const [name,restaurant,qty,width] of [['ord02','Тест Сокол','2,5',390],['ord03','Тест Арбат','3',320]]){
    const phone=await browser.newPage({viewport:{width,height:800},isMobile:true,hasTouch:true});
    phone.on('dialog',d=>d.accept());
    await login(phone,name);
    await expect(phone.getByRole('heading',{name:'Мои заказы',exact:true})).toBeVisible();
    await expect(phone.getByText('Пока нет заказов')).toBeVisible();
    await phone.getByRole('button',{name:'Остатки',exact:true}).click();
    await expect(phone.getByRole('heading',{name:'Остатки появятся позже'})).toBeVisible();
    await phone.getByRole('button',{name:'Мои заказы',exact:true}).click();
    await chooseOrder(phone,'Пилот продукты');
    await expect(phone.locator('.shift-context')).toContainText(restaurant);
    await expect(phone.locator('.shift-item').getByText('кг',{exact:true})).toBeVisible();
    await phone.getByLabel('Рис жасмин, кг').fill(qty);
    expect(await phone.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    if(preview&&width===390)await phone.screenshot({path:join(preview,'wokker-orders-mobile.png'),fullPage:true});
    await phone.getByRole('button',{name:'Передать заказ',exact:true}).click();
    await expect(phone.getByText('На согласовании',{exact:true})).toBeVisible();
    await phone.reload();
    await expect(phone.getByText('На согласовании',{exact:true})).toBeVisible();
    await phone.getByRole('button',{name:/Открыть заказ: Пилот продукты/}).click();
    await expect(phone.getByLabel('Рис жасмин, кг')).toHaveAttribute('readonly','');
    await phone.close();
  }
  // Desktop starts at the same corporate portal, with no second Orders sign-in.
  await page.goto('http://localhost:8769/');
  await page.locator('#username').fill('ord01');
  await page.locator('#password').fill('order-ci-only');
  await page.locator('#submit').click();
  await page.getByRole('link',{name:'Заказы',exact:true}).click();
  await expect(page.locator('#login')).toBeHidden();
  await page.getByRole('button',{name:'Заказы',exact:true}).click();
  const picker=page.getByRole('button',{name:/Открыть бланк: Пилот продукты/});
  await expect(picker).toContainText('Ждём рестораны');
  await page.getByLabel('Поиск поставщика').fill('Несущеcтвующий');
  await page.getByRole('button',{name:'Найти',exact:true}).click();
  await expect(page.getByText('По фильтру ничего не найдено.')).toBeVisible();
  await page.getByLabel('Поиск поставщика').fill('Пилот продукты');
  await page.getByRole('button',{name:'Найти',exact:true}).click();
  await expect(picker).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.setViewportSize({width:1440,height:900});
  await picker.click();
  const picked=page.getByRole('complementary',{name:'Выбранный бланк'});
  await expect(picked.getByRole('listitem').filter({hasText:'Тест Выхино'})).toBeVisible();
  await expect(picked.locator('.tu-reply-list.received li')).toHaveCount(2);
  await expect(picked.locator('.tu-reply-list.waiting li')).toHaveCount(1);
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-queue.png'),fullPage:true});
  // The actual portal request is held on the wire, not delayed by application motion.
  let resumeSummary;
  const summaryGate=new Promise(resolve=>{resumeSummary=resolve;});
  await page.route('**/api/portal/orders/summary',async route=>{
    await summaryGate;
    await route.continue();
  },{times:1});
  await picked.getByRole('button',{name:'Открыть сводную'}).click();
  await expect(page.locator('.tu-order-loading')).toHaveAttribute('aria-busy','true');
  await expect(page.locator('.tu-order-skeleton')).toHaveCSS('opacity','1');
  resumeSummary();
  await expect(page.locator('.tu-qty-total').last()).toHaveText('5,5');
  const restaurants=page.getByRole('complementary',{name:'Рестораны бланка'});
  await expect(restaurants.getByRole('button',{name:/Тест Выхино · Нет ответа/})).toBeVisible();
  await expect(restaurants.getByRole('button',{name:/Чужой ресторан/})).toHaveCount(0);
  await restaurants.getByRole('button',{name:'Ждём',exact:true}).click();
  await expect(restaurants.locator('.tu-branch-site')).toHaveCount(1);
  await expect(page.locator('.tu-branch-total')).toContainText('Нет ответа');
  await expect(page.locator('.tu-branch-amount').last()).toHaveText('—');
  await restaurants.getByRole('button',{name:'Все',exact:true}).click();
  const arbat=restaurants.getByRole('button',{name:/Тест Арбат · Ответил/});
  await arbat.focus();
  await page.keyboard.press('Enter');
  await expect(arbat).toBeFocused();
  const amount=page.getByLabel('Рис жасмин — Тест Арбат',{exact:true});
  const branch=page.locator('.tu-branch-detail-head h2');
  const point=page.locator('.tu-branch-total strong');
  const rowSum=page.locator('.tu-branch-amount').last();
  await expect(branch).toHaveText('Тест Арбат');
  const motion=await page.evaluate(()=>{
    const scope=document.querySelector('.tu-branch-layout');
    // Both actions in the same frame: the final click wins, without a timer or disabled control.
    scope.querySelector('button[aria-label^="Тест Сокол"]').click();
    scope.querySelector('button[aria-label^="Тест Арбат"]').click();
    const list=scope.querySelector('tbody');
    return {selected:scope.querySelector('.tu-branch-detail-head h2').textContent,
      duration:list.getAnimations().at(-1)?.effect.getTiming().duration,
      geometry:list.getAnimations().flatMap(a=>a.effect.getKeyframes().map(f=>f.transform??'none'))};
  });
  expect(motion.selected).toBe('Тест Арбат');
  expect(motion.duration).toBe(145);
  expect(motion.geometry.every(x=>x==='none')).toBe(true);
  await amount.fill('0');
  await expect(rowSum).toHaveText(/^0/);
  const isPulsing=await rowSum.evaluate(el=>el.getAnimations().some(a=>a.effect.getTiming().duration===310));
  expect(isPulsing).toBe(true);
  await expect(amount).toBeFocused();
  const before=await amount.boundingBox();
  await amount.fill('4');
  expect(await amount.boundingBox()).toEqual(before);
  await expect(amount).toBeFocused();
  await expect(point).toHaveText('Нет цены');
  await restaurants.getByRole('button',{name:/Тест Сокол · Ответил/}).click();
  await expect(page.getByLabel('Рис жасмин — Тест Сокол',{exact:true})).toHaveValue('2.5');
  await arbat.click();
  await expect(amount).toHaveValue('4');
  await restaurants.getByRole('button',{name:/Тест Сокол · Ответил/}).click();
  const second=page.getByLabel('Рис жасмин — Тест Сокол',{exact:true});
  await second.fill('7');
  const save=page.getByRole('button',{name:'Проверить правки',exact:true});
  await save.click();
  const desktopReview=page.getByRole('dialog',{name:'Проверить правки'});
  await expect(desktopReview.getByRole('row').filter({hasText:'Тест Арбат'})).toContainText('4');
  await expect(desktopReview.getByRole('row').filter({hasText:'Тест Сокол'})).toContainText('7');
  await desktopReview.getByRole('button',{name:'Отменить правку: Тест Сокол — Рис жасмин',exact:true}).click();
  await expect(desktopReview.getByRole('row').filter({hasText:'Тест Сокол'})).toHaveCount(0);
  await expect(desktopReview.getByRole('row').filter({hasText:'Тест Арбат'})).toContainText('4');
  await page.keyboard.press('Escape');
  await expect(second).toHaveValue('2.5');
  await arbat.click();
  await expect(save).toBeInViewport();
  await page.route('**/api/portal/orders/matrix_save',route=>route.fulfill({status:503,json:{error:'Временно не удалось сохранить.'}}),{times:1});
  const beforeSave=await amount.boundingBox();
  await save.click();
  await desktopReview.getByRole('button',{name:'Сохранить правки',exact:true}).click();
  await expect(page.getByRole('alert')).toHaveText('Временно не удалось сохранить.');
  await expect(amount).toHaveValue('4');
  expect(await amount.boundingBox()).toEqual(beforeSave);
  const savedMatrix=await page.locator('.tu-table').elementHandle();
  const savedInput=await amount.elementHandle();
  let unblockSave;const holdSave=new Promise(r=>unblockSave=r);
  let startedSave;const saveStarted=new Promise(r=>startedSave=r);
  await page.route('**/api/portal/orders/matrix_save',async route=>{startedSave();await holdSave;await route.continue();},{times:1});
  await save.click();
  await desktopReview.getByRole('button',{name:'Сохранить правки',exact:true}).click();
  await saveStarted;
  expect(await savedMatrix.evaluate(n=>n.isConnected)).toBe(true);
  await expect(page.locator('.tu-order-loading')).toHaveCount(0);
  await expect(page.locator('.tu-actions')).toHaveAttribute('aria-busy','true');
  unblockSave();
  // Черновик уже показывает новую сумму. Дожидаемся ответа, прежде чем открывать детализацию.
  await expect(page.locator('#notice')).toHaveText('Правки сохранены.');
  expect(await savedMatrix.evaluate(n=>n.isConnected)).toBe(true);
  expect(await savedInput.evaluate(n=>n.isConnected)).toBe(true);
  await expect(page.locator('.tu-branch-detail-head h2')).toHaveText('Тест Арбат');
  await expect(page.locator('.tu-qty-total').last()).toHaveText('6,5');
  await expect(amount).toBeVisible();
  await expect(amount).toHaveValue('4');
  await page.getByRole('button',{name:'Рис жасмин — по ресторанам',exact:true}).click();
  const breakdown=page.getByRole('dialog',{name:'Рис жасмин'});
  await expect(breakdown.getByText('Всего: 6,5 · кг')).toBeVisible();
  await expect(breakdown.getByRole('row').filter({hasText:'Тест Выхино'})).toContainText('Нет ответа');
  await breakdown.getByRole('button',{name:'Закрыть',exact:true}).last().click();
  await page.setViewportSize({width:1280,height:800});
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.evaluate(()=>{
    document.querySelector('.tu-branch-layout button[aria-label^="Тест Сокол"]').click();
    document.querySelector('.tu-branch-layout button[aria-label^="Тест Арбат"]').click();
  });
  await expect(branch).toHaveText('Тест Арбат');
  expect(await page.locator('.tu-branch-layout').evaluate(el=>el.getAnimations({subtree:true}).length)).toBe(0);
  await page.emulateMedia({reducedMotion:'no-preference'});
  await expect(page.locator('.tu-branch-ledger')).toBeInViewport();
  await expect(page.getByRole('button',{name:'Согласовать',exact:true})).toBeInViewport();
  expect(await page.locator('.tu-scroller').evaluate(e=>e.scrollWidth===e.clientWidth)).toBe(true);
  for(const w of [390,320]){
    await page.setViewportSize({width:w,height:844});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(w);
    await expect(page.getByRole('button',{name:/Изменить дату поставки/})).toBeVisible();
  }
  await page.setViewportSize({width:1440,height:900});
  const today=await page.locator('#date').inputValue();
  const next=new Date(Date.parse(today+'T12:00:00Z')+86400000).toISOString().slice(0,10);
  async function move(to){
    await page.getByRole('button',{name:/Изменить дату поставки/}).click();
    const d=page.getByRole('dialog',{name:'Изменить дату поставки'});
    await d.getByLabel('Новая дата поставки').fill(to);
    await d.getByRole('button',{name:'Сохранить дату'}).click();
    await expect(d).not.toBeVisible();
  }
  await move(next);
  await page.getByRole('button',{name:'Сводная по датам',exact:true}).click();
  await page.getByRole('form',{name:'Фильтры заказов'}).getByLabel('Дата поставки',{exact:true}).fill(next);
  await expect(page.getByRole('button',{name:'Открыть бланк: Пилот продукты, '+next,exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Открыть бланк: Пилот продукты, '+next,exact:true}).dblclick();
  await move(today);
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-summary.png'),fullPage:true});
  const matrix=page.locator('.tu-table');
  const matrixNode=await matrix.elementHandle();
  const requests=[];
  const onRequest=request=>requests.push(request);
  page.on('request',onRequest);
  const finalizeRoute='**/api/**/orders/finalize';
  await page.route(finalizeRoute,route=>route.fulfill({status:503,json:{error:'Временная ошибка проверки'}}),{times:1});
  await page.getByRole('button',{name:'Согласовать',exact:true}).click();
  const approval=page.getByRole('dialog',{name:'Согласовать бланк?'});
  await expect(approval.getByText(/Не ответили/)).toBeVisible();
  const confirm=approval.getByRole('button',{name:'Согласовать',exact:true});
  await confirm.click();
  await expect(approval.getByRole('alert')).toHaveText('Временная ошибка проверки');
  expect(await matrixNode.evaluate(el=>el.isConnected)).toBe(true);
  await confirm.click();
  await expect(approval).not.toBeVisible();
  await expect(page.locator('.tu-context .state-chip')).toHaveText('К отправке');
  expect(await matrixNode.evaluate(el=>el.isConnected)).toBe(true);
  expect(requests.filter(r=>r.isNavigationRequest())).toHaveLength(0);
  expect(requests.filter(r=>r.url().endsWith('/orders/summary'))).toHaveLength(2);
  expect(requests.filter(r=>r.url().endsWith('/orders/finalize'))).toHaveLength(2);
  page.off('request',onRequest);
  const download=page.waitForEvent('download');
  await page.getByRole('button',{name:'Скачать Excel'}).click();
  const file=await download;
  expect(file.suggestedFilename()).toMatch(/\.xlsx$/);
  if(preview)await file.saveAs(join(preview,'wokker-orders-example.xlsx'));
  await supplier.getByRole('button',{name:'Открыть',exact:true}).click();
  await expect(supplier.getByText('На эту дату утверждённых заказов пока нет.')).toBeVisible();
  const review=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  await login(review,'ord02');
  await expect(review.getByText('Одобрен',{exact:true})).toBeVisible();
  await expect(review.getByText('Ещё не отправлен поставщику')).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  const send=page.getByRole('button',{name:'Отметить отправку',exact:true});
  await expect(page.getByRole('button',{name:'Отправить поставщику',exact:true})).toHaveCount(0);
  await expect(send).toHaveAccessibleDescription(/Кнопка только отмечает отправку/);
  const markUrl='**/api/portal/orders/mark_sent';
  await page.route(markUrl,r=>r.abort(),{times:1});
  await send.click();
  await expect(page.locator('#error')).not.toBeEmpty();
  await expect(page.locator('.tu-context').getByText('К отправке',{exact:true})).toBeVisible();
  const nativeDialogs=[];
  page.on('dialog',d=>nativeDialogs.push(d.type()));
  const sendMatrix=await page.locator('.tu-table').elementHandle();
  let unblockSend;const holdSend=new Promise(r=>unblockSend=r);
  let startedSend;const sendStarted=new Promise(r=>startedSend=r);
  await page.route(markUrl,async route=>{startedSend();await holdSend;await route.continue();},{times:1});
  const posted=page.waitForResponse(r=>r.url().endsWith('/api/portal/orders/mark_sent')&&r.request().method()==='POST');
  await send.click();
  await sendStarted;
  await expect(send).toBeDisabled();
  await expect(page.locator('.tu-order-loading')).toHaveCount(0);
  expect(await sendMatrix.evaluate(n=>n.isConnected)).toBe(true);
  unblockSend();
  const response=await posted;
  expect(response.ok()).toBe(true);
  await expect(page.getByRole('dialog')).not.toBeVisible();
  expect(nativeDialogs).toEqual([]);
  await expect(page.locator('.tu-context .state-chip.sent')).toHaveText('Отправлен');
  expect(await sendMatrix.evaluate(n=>n.isConnected)).toBe(true);
  await expect(send).toBeDisabled();
  await expect(page.getByRole('status')).toContainText('WOKKER не отправляет письмо');
  await review.reload();
  await expect(review.getByText('Отправлен поставщику',{exact:true})).toBeVisible();
  if(preview)await review.screenshot({path:join(preview,'wokker-orders-history-mobile.png'),fullPage:true});
  await review.close();
  await supplier.getByRole('button',{name:'Открыть',exact:true}).click();
  await expect(supplier.getByText('На эту дату утверждённых заказов пока нет.')).toBeVisible();
  await page.setViewportSize({width:1440,height:900});
  await page.getByRole('button',{name:'Отменить заказ',exact:true}).click();
  const cancel=page.getByRole('dialog',{name:'Отменить заказ ресторана'});
  await cancel.getByLabel('Ресторан',{exact:true}).selectOption({label:'Тест Арбат'});
  await cancel.getByRole('button',{name:'Отменить только в WOKKER'}).click();
  await expect(restaurants.getByRole('button',{name:/Тест Арбат · Отменён/})).toBeVisible();
  const again=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  again.on('dialog',d=>d.accept());
  await again.goto('http://localhost:8769/');
  await again.locator('#username').fill('ord05');
  await again.locator('#password').fill('order-ci-only');
  await again.locator('#submit').click();
  await again.getByRole('link',{name:'Заказы',exact:true}).click();
  await expect(again.locator('body')).toHaveClass(/mobile-shift-shell/);
  const historical=again.getByRole('listitem').filter({hasText:'Отменён ТУ'});
  await expect(historical).toBeVisible();
  await historical.getByRole('button',{name:/Открыть заказ: Пилот продукты/}).click();
  await expect(again.getByLabel('Рис жасмин, кг')).toHaveValue('4');
  await again.getByRole('button',{name:'Назад',exact:true}).click();
  await chooseOrder(again,'Пилот продукты',{restaurant:'Тест Арбат'});
  await expect(again.getByLabel('Рис жасмин, кг')).toHaveValue('');
  await again.getByLabel('Рис жасмин, кг').fill('7');
  await again.getByRole('button',{name:'Передать заказ',exact:true}).click();
  await again.getByRole('dialog',{name:'Передать заказ ТУ?'}).getByRole('button',{name:'Передать заказ',exact:true}).click();
  await expect(again.getByText('На согласовании',{exact:true})).toBeVisible();
  await expect(historical).toBeVisible();
  await page.getByRole('button',{name:'← К заказам',exact:true}).click();
  await page.getByRole('button',{name:/Открыть бланк: Пилот продукты, .*повторный заказ/}).dblclick();
  await expect(page.locator('.tu-qty-total').last()).toHaveText('7');
  await expect(page.getByRole('columnheader',{name:/Тест Сокол/})).toHaveCount(0);
  await supplier.getByRole('button',{name:'Открыть',exact:true}).click();
  await expect(supplier.getByText('На эту дату утверждённых заказов пока нет.')).toBeVisible();
  await again.close();

  await supplier.close();
});

test('owner imports and assigns a template, edits a product and receiving hours',async({page})=>{
  page.on('dialog',d=>d.accept());
  // The legacy hostname and a copied address must return to the portal.
  await page.goto('/admin');
  await expect(page).toHaveURL('http://localhost:8769/');
  await page.locator('#username').fill('ord01');
  await page.locator('#password').fill('order-ci-only');
  await page.locator('#submit').click();
  await expect(page.locator('#workdesk-admin')).toBeVisible();
  await page.goto('http://localhost:8769/admin');
  await expect(page).toHaveURL('http://localhost:8769/');
  await page.locator('#workdesk-admin').click();
  await expect(page).toHaveURL('http://localhost:8769/admin');
  await expect(page.locator('#app')).toBeVisible();
  await page.locator('.nav-item[data-page="restaurants"]').click();
  await page.getByRole('button',{name:'Тест Сокол',exact:true}).click();
  await page.locator('#workspace-restaurant-edit').click();
  await page.getByLabel('Приёмка с').fill('09:00');
  await page.getByLabel('Приёмка до').fill('13:00');
  await page.locator('#er-save').click();
  await page.getByRole('button',{name:'Тест Сокол',exact:true}).click();
  await expect(page.locator('#modal-body')).toContainText('09:00–13:00');

  await login(page,'ord01');
  await chooseSuppliers(page);
  const pack={version:1,suppliers:[{
    name:"Импорт для теста",sheet:"Матрица",headers:["№","Товар","Единица","Цена"],header_row:6,unit_column:3,
    site_fields:{name:3,address:4,window:5,phone:6},suffixes:["к"],
    sites:[{name:"Название в бланке",aliases:[]}],
    items:[{sku:"test-1",name:"Тестовый товар",unit:"кг",article:"005",row:7,hidden:false,cells:["005","Тестовый товар","кг","4.68"]}]
  }]};
  await page.getByRole('button',{name:'Бланки Excel'}).click();
  await page.getByLabel('Также создать компании с названиями из бланков').check();
  await page.getByLabel('Файл бланков').setInputFiles({name:'demo.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(pack))});
  await page.getByRole('button',{name:'Проверить файл'}).click();
  await expect(page.getByText('В заказе: 1 · скрыто: 0')).toBeVisible();
  await page.getByRole('button',{name:'Добавить бланки'}).click();
  await expect(page.getByRole('status')).toContainText('Новые бланки добавлены');
  await chooseSuppliers(page);
  await page.getByRole('button',{name:'Выбрать компанию: Импорт для теста'}).click();
  await page.getByRole('button',{name:'Бланк и рестораны',exact:true}).click();
  await expect(page.getByLabel('Бланк поставщика').locator('option:checked')).toHaveText('Импорт для теста');
  await page.getByText('Рестораны в Excel',{exact:true}).click();
  await page.getByLabel('Название в бланке').selectOption('order-a');
  await page.getByRole('button',{name:'Сохранить рестораны'}).click();
  await expect(page.getByRole('status')).toHaveText('Колонки ресторанов настроены.');
  await page.getByText('Рестораны в Excel',{exact:true}).click();
  await expect(page.getByLabel('Название в бланке')).toHaveValue('order-a');
  await page.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.getByRole('button',{name:'Товары компании',exact:true}).click();
  for(const w of [390,320]){
    await page.setViewportSize({width:w,height:820});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(w);
  }
  await page.setViewportSize({width:1440,height:900});
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-products.png')});
  await page.getByText('Тестовый товар',{exact:true}).click();
  await page.getByLabel('Название товара').fill('Новое имя товара');
  await expect(page.getByLabel('Цена за единицу, ₽')).toHaveValue('4,68');
  await page.getByLabel('Цена за единицу, ₽').fill('7,50');
  const excelRow=page.getByLabel('Строка Excel',{exact:true});
  await expect(excelRow).toHaveValue('7');
  await excelRow.fill('6');
  await page.getByRole('button',{name:'Сохранить',exact:true}).click();
  expect(await excelRow.evaluate(el=>el.validity.rangeUnderflow)).toBe(true);
  await excelRow.fill('11');
  await page.getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(page.getByRole('status')).toHaveText('Строка Excel изменена для новых заказов.');
  const search=page.getByRole('searchbox',{name:'Поиск товаров',exact:true});
  await search.fill('77');
  await expect(page.getByText('Ничего не найдено.',{exact:true})).toBeVisible();
  await search.fill('11');
  await expect(page.getByText('Новое имя товара',{exact:true})).toBeVisible();
  await expect(page.locator('.products-table tbody td[data-title="Строка Excel"]')).toHaveText('11');
  await page.getByText('Новое имя товара',{exact:true}).click();
  for(const w of [390,320]){
    await page.setViewportSize({width:w,height:820});
    expect(await page.getByRole('dialog').evaluate(n=>n.scrollWidth)).toBeLessThanOrEqual(w);
  }
  await page.setViewportSize({width:1440,height:900});
  await expect(page.getByRole('button',{name:'Сохранить',exact:true})).toBeInViewport();
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-product-admin.png')});
  await page.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.getByRole('button',{name:'Добавить товар',exact:true}).click();
  const add=page.getByRole('dialog',{name:'Добавить товар'});
  await add.getByLabel('Название товара').fill('Новая упаковка');
  await add.getByLabel('Артикул').fill('00077');
  await add.getByLabel('Единица измерения').fill('коробка');
  await add.getByLabel('Строка Excel').fill('11');
  await add.getByRole('button',{name:'Добавить в бланк'}).click();
  await expect(add.getByRole('alert')).toContainText('Строка 11 уже занята');
  await add.getByLabel('Строка Excel').fill('12');
  await add.getByRole('button',{name:'Добавить в бланк'}).click();
  await expect(page.getByRole('status')).toHaveText('Товар добавлен в бланк.');
  await page.getByRole('button',{name:'Как видит ресторан',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Новый заказ'}).getByText('Новая упаковка',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Назад к товарам',exact:true}).click();
  await page.getByRole('button',{name:'Выйти',exact:true}).click();
  await login(page,'ord02');
  await chooseOrder(page,'Импорт для теста');
  await expect(page.getByText('005 · 7,50 ₽')).toBeVisible();
  await page.getByLabel('Новое имя товара, кг').fill('2');
  await page.getByLabel('Единица заказа: Новое имя товара').selectOption('к');
  await page.getByRole('button',{name:'Передать заказ',exact:true}).click();
  await expect(page.getByRole('listitem').filter({hasText:'Импорт для теста'})).toContainText('На согласовании');
});

test('owner can block an item while a manager has the form open',async({browser,page})=>{
  const phone=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  phone.on('dialog',d=>d.accept());
  await login(phone,'ord03');
  await chooseOrder(phone,'Импорт для теста');
  const amount=phone.getByLabel('Новое имя товара, кг');
  await amount.fill('2');
  // The initial territory summary can still be loading when the owner opens settings.
  let releaseSummary;
  const initialSummary = new Promise(resolve => { releaseSummary=resolve; });
  await page.route('**/api/orders/summary', async route => {
    await initialSummary;
    await route.continue();
  }, {times:1});
  try {
    await login(page,'ord01');
    await chooseSuppliers(page);
    await page.getByRole('button',{name:'Выбрать компанию: Импорт для теста'}).click();
    await page.getByRole('button',{name:'Товары компании',exact:true}).click();
  } finally { releaseSummary(); }
  await page.getByRole('button',{name:'Заблокировать: Новое имя товара',exact:true}).click();
  await expect(page.getByRole('status')).toContainText('Товар скрыт');
  await page.getByRole('button',{name:'Как видит ресторан',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Новый заказ'}).getByText('Новое имя товара',{exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Назад к товарам',exact:true}).click();
  await phone.getByRole('button',{name:'Передать заказ',exact:true}).click();
  await expect(phone.locator('#error')).toContainText('временно заблокирован');
  await phone.getByRole('button',{name:'Изменить выбор',exact:true}).click();
  await phone.getByRole('dialog',{name:'Новый заказ'}).getByRole('combobox',{name:'Поставщик',exact:true}).selectOption({label:'Импорт для теста'});
  await phone.getByRole('dialog',{name:'Новый заказ'}).getByRole('button',{name:'Создать',exact:true}).click();
  await expect(phone.getByRole('heading',{name:'Позиции заказа'})).toBeVisible();
  await expect(amount).toHaveCount(0);
  await page.getByRole('button',{name:'Разблокировать: Новое имя товара',exact:true}).click();
  await expect(page.getByRole('status')).toHaveText('Товар снова доступен ресторанам поставщика.');
  await phone.getByRole('button',{name:'Изменить выбор',exact:true}).click();
  await phone.getByRole('dialog',{name:'Новый заказ'}).getByRole('combobox',{name:'Поставщик',exact:true}).selectOption({label:'Импорт для теста'});
  await phone.getByRole('dialog',{name:'Новый заказ'}).getByRole('button',{name:'Создать',exact:true}).click();
  await expect(amount).toBeEditable();
  await phone.close();
});

test('shared template keeps the second supplier hidden until a restaurant is assigned',async({browser,page})=>{
  page.on('dialog',d=>d.accept());
  await login(page,'ord01');
  await chooseSuppliers(page);
  await page.getByText('+ Добавить компанию',{exact:true}).click();
  await page.getByLabel('Название компании').fill('Другая компания');
  await page.getByRole('button',{name:'Добавить компанию',exact:true}).click();
  await expect(page.getByRole('status')).toHaveText('Компания добавлена. Бланк уже назначен.');
  await page.getByRole('button',{name:'Назначения ресторанов',exact:true}).click();
  await page.getByLabel('Поставщик для выбранных ресторанов').selectOption({label:'Другая компания'});
  await page.getByLabel('Тест Выхино',{exact:true}).check();
  await page.getByRole('button',{name:'Назначить выбранным'}).click();
  await page.getByRole('button',{name:'Сохранить',exact:true}).click();
  await expect(page.getByRole('status')).toContainText('Поставщики назначены');
  for(const [loginName,allowed,hidden] of [['ord04','Другая компания','Импорт для теста'],['ord02','Импорт для теста','Другая компания']]){
    const rest=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    await login(rest,loginName);
    await rest.getByRole('button',{name:'Создать заказ',exact:true}).click();
    const picker=rest.getByRole('dialog',{name:'Новый заказ'});
    const today=await picker.getByLabel('Дата поставки').inputValue();
    const tomorrow=new Date(Date.parse(today+'T12:00:00Z')+86400000).toISOString().slice(0,10);
    await picker.getByLabel('Дата поставки').fill(tomorrow);
    await expect(picker.getByRole('combobox',{name:'Поставщик',exact:true}).locator('option').filter({hasText:allowed})).toHaveCount(1);
    await expect(picker.getByRole('combobox',{name:'Поставщик',exact:true}).locator('option').filter({hasText:hidden})).toHaveCount(0);
    await rest.close();
  }
  // The missing restaurant can be added directly without changing its permanent supplier.
  await page.getByRole('button',{name:'Заказы',exact:true}).click();
  await page.getByLabel('Поиск поставщика').fill('Импорт для теста');
  await page.getByRole('button',{name:'Найти',exact:true}).click();
  await page.getByRole('button',{name:/Открыть бланк: Импорт для теста/}).dblclick();
  const rice=page.getByLabel('Новое имя товара — Тест Сокол',{exact:true});
  const riceUnit=page.getByLabel('Единица: Новое имя товара — Тест Сокол',{exact:true});
  await expect(riceUnit.locator('..')).toHaveClass('tu-unit');
  await expect(rice.locator('..').locator('select')).toHaveCount(0);
  await riceUnit.focus();
  await page.keyboard.press('Tab');
  await expect(rice).toBeFocused();
  await riceUnit.selectOption('к');
  await rice.fill('4');
  await page.getByRole('button',{name:'+ Добавить ресторан',exact:true}).click();
  const add=page.getByRole('dialog',{name:'Добавить ресторан'});
  await add.getByLabel('Ресторан',{exact:true}).selectOption({label:'Тест Выхино'});
  await add.getByRole('button',{name:'Добавить',exact:true}).click();
  await expect(rice).toHaveValue('4');
  const manual=page.getByLabel('Новое имя товара — Тест Выхино',{exact:true});
  await manual.fill('2');
  await page.getByRole('button',{name:'Проверить правки',exact:true}).click();
  await page.getByRole('dialog',{name:'Проверить правки'}).getByRole('button',{name:'Сохранить правки',exact:true}).click();
  const sites=page.getByRole('complementary',{name:'Рестораны бланка'});
  await expect(sites.getByRole('button',{name:'Тест Выхино · Внесено ТУ'})).toHaveAttribute('aria-pressed','true');
  await sites.getByRole('button',{name:'Тест Сокол · Ответил'}).click();
  await expect(riceUnit).toHaveValue('к');
  await expect(rice).toHaveValue('4');
  await expect(riceUnit.locator('..')).toHaveClass('tu-unit');
  await expect(rice.locator('..').locator('select')).toHaveCount(0);
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-desktop-unit-left.png')});
  for(const w of [390,320]){
    await page.setViewportSize({width:w,height:844});
    await expect(riceUnit.locator('..')).toHaveClass(/tu-quantity/);
    await expect(riceUnit).toHaveValue('к');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(w);
    await expect(page.getByRole('button',{name:'Отменить заказ',exact:true})).toBeVisible();
  }
  await page.setViewportSize({width:1280,height:800});
  await expect(riceUnit.locator('..')).toHaveClass('tu-unit');
  await expect(riceUnit).toHaveValue('к');
  await expect(rice.locator('..').locator('select')).toHaveCount(0);
  await page.setViewportSize({width:1440,height:900});
  await chooseSuppliers(page);
  await page.getByRole('button',{name:'Выбрать компанию: Импорт для теста'}).click();
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-companies.png'),fullPage:true});
  await page.getByRole('button',{name:'Удалить компанию',exact:true}).click();
  const archiveDialog=page.getByRole('dialog',{name:'Удалить компанию «Импорт для теста»?'});
  const archiveButton=archiveDialog.getByRole('button',{name:'Удалить компанию',exact:true});
  await expect(archiveButton).toBeDisabled();
  // The unassigned test territory still uses this company's default supplier.
  await expect(archiveDialog.getByText('Ресторанов, для которых поменяется поставщик новых заказов: 3.')).toBeVisible();
  await archiveDialog.getByLabel('Что сделать с новыми заказами').selectOption({label:'Другая компания'});
  await expect(archiveButton).toBeEnabled();
  let simulateConflict=true;
  const configRoute=async route=>{
    if(simulateConflict&&route.request().postDataJSON().action==='archive_supplier'){
      simulateConflict=false;
      await route.fulfill({status:409,json:{error:'В тесте список компаний изменился.'}});
    }else await route.continue();
  };
  await page.route('**/api/orders/configure',configRoute);
  await archiveButton.click();
  await expect(archiveDialog.getByRole('alert')).toHaveText('В тесте список компаний изменился.');
  await expect(archiveButton).toBeEnabled();
  await archiveButton.click();
  await page.unroute('**/api/orders/configure',configRoute);
  await expect(page.getByRole('status')).toHaveText('Компания удалена из действующих. Старые заказы сохранены.');
  await expect(page.getByRole('button',{name:'Выбрать компанию: Импорт для теста'})).toHaveCount(0);
  await page.getByRole('button',{name:/^Архив/}).click();
  await expect(page.getByRole('button',{name:'Выбрать компанию: Импорт для теста'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Вернуть компанию'})).toBeVisible();
  await page.getByRole('button',{name:'Заказы',exact:true}).click();
  await page.getByRole('button',{name:/Открыть бланк: Импорт для теста/}).dblclick();
  await page.getByRole('button',{name:'Отменить заказ',exact:true}).click();
  const cancel=page.getByRole('dialog',{name:'Отменить заказ ресторана'});
  await cancel.getByLabel('Ресторан',{exact:true}).selectOption({label:'Тест Выхино'});
  await cancel.getByRole('button',{name:'Подтвердить отмену'}).click();
  await expect(page.getByRole('complementary',{name:'Рестораны бланка'}).getByRole('button',{name:'Тест Выхино · Отменён'})).toBeVisible();
  await expect(rice).toHaveValue('4');
  const cancelled=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  await login(cancelled,'ord04');
  await expect(cancelled.getByRole('listitem').filter({hasText:'Импорт для теста'})).toContainText('Отменён ТУ');
  await cancelled.close();
  await chooseSuppliers(page);
  const past=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  await login(past,'ord02');
  await past.getByRole('button',{name:/Открыть заказ: Импорт для теста/}).click();
  await expect(past.getByLabel('Новое имя товара, кг')).toHaveAttribute('readonly','');
  await past.close();
  await page.getByRole('button',{name:/^Действующие/}).click();
  await page.getByRole('button',{name:'Выбрать компанию: Другая компания'}).click();
  await page.getByRole('button',{name:'Удалить компанию',exact:true}).click();
  const remove=page.getByRole('dialog',{name:'Удалить компанию «Другая компания»?'});
  await expect(remove.getByLabel('Что сделать с новыми заказами')).toHaveValue('no-replacement');
  await expect(remove.getByText('Без замены эти рестораны не смогут оформить новый заказ',{exact:false})).toBeVisible();
  await remove.getByRole('button',{name:'Удалить компанию',exact:true}).click();
  await expect(page.getByRole('status')).toContainText('Компания удалена из действующих');
  await page.getByRole('button',{name:'По ресторанам',exact:true}).click();
  const routing=page.getByRole('combobox',{name:'Поставщик: Тест Выхино',exact:true});
  await expect(routing).toHaveValue('');
  await expect(routing.locator('option:checked')).toHaveText('Не назначен');
});

test('mobile shift manager orders for a selected restaurant without losing unsubmitted quantities',async({browser})=>{
  const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  const owner=await browser.newPage();
  await login(owner,'ord01');
  await chooseSuppliers(owner);
  await owner.getByText('+ Добавить компанию',{exact:true}).click();
  await owner.getByText('Создать поставщика вручную',{exact:true}).click();
  const supplier='Продукты и упаковка · тест';
  await owner.getByLabel('Название',{exact:true}).fill(supplier);
  await owner.getByLabel('Бланк:').fill([
    'BOWL | Салатник 750 мл | коробка','LID | Крышка для салатника | шт',
    'RICE | Рис жасмин | кг','OIL | Масло растительное | л',
    'SOY | Соус соевый | л','WRAP | Пакет бумажный | уп',
    ...Array.from({length:12},(_,i)=>'TEST-'+i+' | Тестовый товар '+(i+1)+' | шт')
  ].join('\n'));
  await owner.getByRole('button',{name:'Создать поставщика'}).click();
  await expect(owner.getByRole('status')).toHaveText('Поставщик и бланк созданы.');
  await owner.close();
  const dialogs=[];
  page.on('dialog',async d=>{dialogs.push(d.message());if(dialogs.length===1)await d.dismiss();else await d.accept();});
  await page.goto('http://localhost:8769/');
  await page.locator('#username').fill('ord05');
  await page.locator('#password').fill('order-ci-only');
  await page.locator('#submit').click();
  const orders=page.getByRole('link',{name:'Заказы',exact:true});
  await expect(orders).toBeVisible();
  await orders.click();
  await expect(page).toHaveURL('http://localhost:8769/orders');
  await expect(page.getByRole('heading',{name:'Мои заказы',exact:true})).toBeVisible();
  const today=await page.locator('#date').inputValue();
  const tomorrow=new Date(Date.parse(today+'T12:00:00Z')+86400000).toISOString().slice(0,10);
  await chooseOrder(page,supplier,{restaurant:'Тест Арбат',date:tomorrow,capture:true});
  await expect(page.locator('.shift-context')).toContainText('Тест Арбат');
  await expect(page.locator('.shift-context')).toContainText(supplier);
  const search=page.getByRole('searchbox',{name:'Поиск по названию или коду'});
  await search.fill('BOWL');
  const bowl=page.locator('.shift-item').filter({hasText:'Салатник 750 мл'});
  const unit=bowl.getByText('коробка',{exact:true});
  await expect(unit).toBeVisible();
  expect((await unit.boundingBox()).x).toBeLessThan((await bowl.getByRole('textbox').boundingBox()).x);
  await bowl.getByRole('textbox').fill('2');
  await expect(page.getByLabel('Рис жасмин, кг')).not.toBeVisible();
  await search.fill('');
  await expect(page.locator('.shift-item').filter({hasText:'Крышка для салатника'}).getByText('штука',{exact:true})).toBeVisible();
  await page.getByLabel('Рис жасмин, кг').fill('4,5');
  await expect(page.locator('.shift-position-count')).toHaveText('2');
  for(const width of [1440,768,390,320]){
    await page.setViewportSize({width,height:844});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    if(preview&&[1440,390].includes(width))await page.screenshot({path:join(preview,`wokker-orders-shift-form-${width}.png`)});
    if(width<=390){
      expect((await unit.boundingBox()).x).toBeLessThan((await bowl.getByRole('textbox').boundingBox()).x);
      const action=await page.getByRole('button',{name:'Передать заказ',exact:true}).boundingBox();
      expect(action.y+action.height).toBeLessThan(844);
    }
  }
  await page.getByRole('button',{name:'Назад',exact:true}).click();
  await expect(page.getByLabel('Рис жасмин, кг')).toHaveValue('4,5');
  expect(dialogs[0]).toContain('не сохранены');
  await page.getByRole('button',{name:'Передать заказ',exact:true}).click();
  const review=page.getByRole('dialog',{name:'Передать заказ ТУ?'});
  await expect(review).toContainText('Салатник 750 мл');
  await expect(review).toContainText('4,5 кг');
  await expect(review).toContainText('Поставщику он напрямую не отправляется.');
  await review.getByRole('button',{name:'Вернуться к бланку'}).click();
  await expect(page.getByLabel('Рис жасмин, кг')).toHaveValue('4,5');
  await page.getByRole('button',{name:'Передать заказ',exact:true}).click();
  await review.getByRole('button',{name:'Передать заказ',exact:true}).click();

  const row=page.getByRole('listitem').filter({hasText:supplier}).filter({hasText:'Тест Арбат'}).filter({hasText:'На согласовании'});
  await expect(row).toContainText(supplier);
  if(preview){
    await page.setViewportSize({width:1440,height:900});
    await page.screenshot({path:join(preview,'wokker-orders-shift-history.png'),fullPage:true});
  }
  await row.getByRole('button',{name:/Открыть заказ/}).click();
  const quantity=page.getByLabel('Рис жасмин, кг');
  await expect(quantity).toHaveAttribute('readonly','');
  await expect(quantity).toHaveValue('4.5');
  await expect(page.getByRole('button',{name:'Передать заказ',exact:true})).toHaveCount(0);
  await page.close();
});

test('product blocking updates the affected row without refetching or moving the catalogue',async({page})=>{
  await login(page,'ord01');
  await chooseSuppliers(page);
  await page.getByText('+ Добавить компанию',{exact:true}).click();
  await page.getByText('Создать поставщика вручную',{exact:true}).click();
  await page.getByLabel('Название',{exact:true}).fill('Проверка прокрутки товаров');
  await page.getByLabel('Бланк:').fill(Array.from({length:32},(_,i)=>'ROW-'+(i+1)+' | Позиция '+(i+1)+' | кг').join('\n'));
  await page.getByRole('button',{name:'Создать поставщика'}).click();
  await expect(page.getByRole('status')).toHaveText('Поставщик и бланк созданы.');
  await page.getByRole('button',{name:'Товары',exact:true}).click();
  const catalogReads=[];
  page.on('request',req=>{
    if(req.url().endsWith('/api/orders/configure')&&req.postDataJSON()?.action==='catalog')catalogReads.push(req.url());
  });
  await page.getByRole('button',{name:'Проверка прокрутки товаров',exact:true}).click();
  const search=page.getByRole('searchbox',{name:'Поиск товаров',exact:true});
  await search.fill('Позиция');
  const target=page.getByRole('button',{name:'Заблокировать: Позиция 18',exact:true});
  const letThrough=page.getByRole('button',{name:'Разблокировать: Позиция 18',exact:true});
  const neighbor=page.locator('tr[data-sku="ROW-17"]');
  await expect(target).toBeVisible();
  await page.setViewportSize({width:390,height:720});
  await target.scrollIntoViewIfNeeded();
  await page.evaluate(()=>{
    window.savedCatalogue=document.querySelector('.products-table');
    window.savedNeighbor=document.querySelector('tr[data-sku="ROW-17"]');
    window.savedProduct=document.querySelector('tr[data-sku="ROW-18"]');
  });
  const position=await page.evaluate(()=>window.scrollY);
  expect(position).toBeGreaterThan(100);
  const oldReads=catalogReads.length;
  for(const [action,next] of [[target,letThrough],[letThrough,target]]){
    await action.click();
    await expect(next).toBeVisible();
    await expect(next).toBeEnabled();
    await expect(search).toHaveValue('Позиция');
    expect(await page.evaluate(()=>window.savedCatalogue===document.querySelector('.products-table')&&
      window.savedNeighbor===document.querySelector('tr[data-sku="ROW-17"]')&&
      window.savedProduct===document.querySelector('tr[data-sku="ROW-18"]'))).toBe(true);
    expect(Math.abs(await page.evaluate(()=>window.scrollY)-position)).toBeLessThan(3);
  }
  await page.getByRole('button',{name:/^В бланке/}).click();
  await target.scrollIntoViewIfNeeded();
  await target.click();
  await expect(target).toHaveCount(0);
  await expect(page.getByRole('button',{name:/^В бланке/})).toHaveAttribute('aria-pressed','true');
  await expect(search).toHaveValue('Позиция');
  await expect(neighbor).toBeVisible();
  expect(await page.evaluate(()=>window.savedNeighbor===document.querySelector('tr[data-sku="ROW-17"]'))).toBe(true);
  expect(catalogReads).toHaveLength(oldReads);
});
