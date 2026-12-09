const {defineConfig}=require('@playwright/test');
module.exports=defineConfig({
  testDir:'.',testMatch:'procurement.e2e.js',timeout:45000,workers:1,
  use:{baseURL:'http://127.0.0.1:8769',browserName:'chromium',viewport:{width:1440,height:900},
       launchOptions:process.env.CHROMIUM_BIN?{executablePath:process.env.CHROMIUM_BIN}:{}},
  webServer:{command:'cd ../.. && PYTHONPATH=. python tests/browser/procurement_e2e_server.py',
             url:'http://127.0.0.1:8769/orders',timeout:120000,reuseExistingServer:false}
});
