const {test,expect}=require('@playwright/test');
const {join}=require('node:path');
const preview=process.env.PROCUREMENT_PREVIEW_DIR;

async function login(page,login){
  await page.goto('/orders');
  await page.getByLabel('Логин').fill(login);
  await page.getByLabel('Пароль').fill('order-ci-only');
  await page.getByRole('button',{name:'Войти',exact:true}).click();
}
test('real desktop and mobile order workflow',async({browser,page})=>{
  page.on('dialog',d=>d.accept());
  await login(page,'ord01');
  await page.getByRole('button',{name:'Поставщики',exact:true}).click();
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
    await phone.getByRole('button',{name:'Сделать заказ',exact:true}).click();
    await expect(phone.getByRole('combobox',{name:'Ресторан',exact:true})).toContainText(restaurant);
    await expect(phone.getByRole('combobox',{name:'Ресторан',exact:true}).locator('option')).toHaveCount(1);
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
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-queue.png'),fullPage:true});
  await picker.click();
  await expect(page.locator('.tu-qty-total').last()).toHaveText('5,5');
  await expect(page.getByText('Нет заказа',{exact:true})).toBeVisible();
  await page.getByLabel('Рис жасмин — Тест Арбат',{exact:true}).fill('4');
  await page.getByRole('button',{name:'Сохранить правки'}).click();
  await expect(page.locator('.tu-qty-total').last()).toHaveText('6,5');
  await expect(page.getByText('Изменено ТУ',{exact:true})).toBeVisible();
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
  await page.getByRole('button',{name:'Открыть бланк: Пилот продукты, '+next,exact:true}).click();
  await move(today);
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-summary.png'),fullPage:true});
  await page.getByRole('button',{name:'Согласовать',exact:true}).click();
  const approval=page.getByRole('dialog',{name:'Согласовать бланк?'});
  await expect(approval.getByText(/Не ответили/)).toBeVisible();
  await approval.getByRole('button',{name:'Согласовать',exact:true}).click();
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
  await page.getByRole('button',{name:'Отправить поставщику',exact:true}).click();
  await page.getByRole('dialog').getByRole('button',{name:'В кабинет поставщика',exact:true}).click();
  await expect(page.locator('.tu-context').getByText('Передано',{exact:true})).toBeVisible();
  await review.reload();
  await expect(review.getByText('Отправлен поставщику',{exact:true})).toBeVisible();
  if(preview)await review.screenshot({path:join(preview,'wokker-orders-history-mobile.png'),fullPage:true});
  await review.close();
  await supplier.getByRole('button',{name:'Открыть',exact:true}).click();
  await expect(supplier.getByText('6,5 кг')).toBeVisible();
  await expect(supplier.getByText('Причина правки')).toHaveCount(0);
  await supplier.close();
});

test('owner imports and assigns a template, edits a product and receiving hours',async({page})=>{
  page.on('dialog',d=>d.accept());
  await page.goto('/admin');
  await page.locator('#login-login').fill('ord01');
  await page.locator('#login-password').fill('order-ci-only');
  await page.locator('#login-btn').click();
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
  await page.getByRole('button',{name:'Поставщики',exact:true}).click();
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
  await page.getByRole('button',{name:'Поставщики',exact:true}).click();
  await page.getByRole('button',{name:'Выбрать компанию: Импорт для теста'}).click();
  await page.getByRole('button',{name:'Бланк и товары',exact:true}).click();
  await expect(page.getByLabel('Бланк поставщика').locator('option:checked')).toHaveText('Импорт для теста');
  await page.getByText('Рестораны в Excel',{exact:true}).click();
  await page.getByLabel('Название в бланке').selectOption('order-a');
  await page.getByRole('button',{name:'Сохранить рестораны'}).click();
  await expect(page.getByRole('status')).toHaveText('Колонки ресторанов настроены.');
  await page.getByText('Рестораны в Excel',{exact:true}).click();
  await expect(page.getByLabel('Название в бланке')).toHaveValue('order-a');
  await page.getByText('Карточки товаров · 1',{exact:true}).click();
  await page.getByText('Тестовый товар',{exact:true}).click();
  await page.getByLabel('Название товара').fill('Новое имя товара');
  await expect(page.getByLabel('Цена, ₽')).toHaveValue('4,68');
  await page.getByLabel('Цена, ₽').fill('7,50');
  await page.getByRole('button',{name:'Сохранить карточку'}).click();
  await expect(page.getByRole('status')).toHaveText('Карточка сохранена для новых заказов.');
  await page.getByText('Карточки товаров · 1',{exact:true}).click();
  await expect(page.getByText('Новое имя товара',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.getByRole('button',{name:'Выйти',exact:true}).click();
  await login(page,'ord02');
  await page.getByRole('button',{name:'Сделать заказ',exact:true}).click();
  await page.getByRole('combobox',{name:'Поставщик',exact:true}).selectOption({label:'Импорт для теста'});
  await expect(page.getByText('кг · 005 · 7,50 ₽')).toBeVisible();
  await page.getByLabel('Новое имя товара, кг').fill('2');
  await page.getByLabel('Единица заказа: Новое имя товара').selectOption('к');
  await page.getByRole('button',{name:'Передать заказ',exact:true}).click();
  await expect(page.getByRole('listitem').filter({hasText:'Импорт для теста'})).toContainText('На согласовании');
});

test('owner can block an item while a manager has the form open',async({browser,page})=>{
  const phone=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  phone.on('dialog',d=>d.accept());
  await login(phone,'ord03');
  await phone.getByRole('button',{name:'Сделать заказ',exact:true}).click();
  await phone.getByRole('combobox',{name:'Поставщик',exact:true}).selectOption({label:'Импорт для теста'});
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
    await page.getByRole('button',{name:'Поставщики',exact:true}).click();
    await page.getByRole('button',{name:'Выбрать компанию: Импорт для теста'}).click();
    await page.getByRole('button',{name:'Бланк и товары',exact:true}).click();
  } finally { releaseSummary(); }
  await page.getByText('Карточки товаров · 1',{exact:true}).click();
  await page.getByText('Новое имя товара',{exact:true}).click();
  await page.getByRole('button',{name:'Временно заблокировать'}).click();
  await expect(page.getByRole('status')).toContainText('Позиция заблокирована');
  await phone.getByRole('button',{name:'Передать заказ',exact:true}).click();
  await expect(phone.locator('#error')).toContainText('временно заблокирован');
  await phone.getByRole('button',{name:'Открыть',exact:true}).click();
  await expect(amount).toHaveAttribute('readonly','');
  await expect(phone.getByText('Временно заблокирован',{exact:true})).toBeVisible();
  await page.getByText('Карточки товаров · 1',{exact:true}).click();
  await page.getByText('Новое имя товара · заблокирован',{exact:true}).click();
  await page.getByRole('button',{name:'Разблокировать позицию'}).click();
  await expect(page.getByRole('status')).toHaveText('Позиция снова доступна.');
  await phone.getByRole('button',{name:'Открыть',exact:true}).click();
  await expect(amount).toBeEditable();
  await phone.close();
});

test('shared template keeps the second supplier hidden until a restaurant is assigned',async({browser,page})=>{
  page.on('dialog',d=>d.accept());
  await login(page,'ord01');
  await page.getByRole('button',{name:'Поставщики',exact:true}).click();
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
    await rest.getByRole('button',{name:'Сделать заказ',exact:true}).click();
    await expect(rest.getByRole('heading',{name:'Позиции заказа'})).toBeVisible();
    await expect(rest.getByRole('combobox',{name:'Поставщик',exact:true}).locator('option').filter({hasText:allowed})).toHaveCount(1);
    await expect(rest.getByRole('combobox',{name:'Поставщик',exact:true}).locator('option').filter({hasText:hidden})).toHaveCount(0);
    await rest.close();
  }
  await page.getByRole('button',{name:'Поставщики',exact:true}).click();
  await page.getByRole('button',{name:'Выбрать компанию: Импорт для теста'}).click();
  if(preview)await page.screenshot({path:join(preview,'wokker-orders-companies.png'),fullPage:true});
  await page.getByRole('button',{name:'Удалить компанию',exact:true}).click();
  const archiveDialog=page.getByRole('dialog',{name:'Удалить компанию «Импорт для теста»?'});
  const archiveButton=archiveDialog.getByRole('button',{name:'Удалить компанию',exact:true});
  await expect(archiveButton).toBeDisabled();
  await expect(archiveDialog.getByText('Ресторанов, для которых поменяется поставщик новых заказов: 2.')).toBeVisible();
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
