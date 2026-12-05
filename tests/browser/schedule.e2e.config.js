const {defineConfig}=require('@playwright/test');
module.exports=defineConfig({
 testDir:'.',testMatch:'schedule.e2e.js',timeout:45000,retries:0,workers:1,
 use:{baseURL:'http://127.0.0.1:8766',browserName:'chromium',viewport:{width:1440,height:900},trace:'retain-on-failure'},
 webServer:{command:'cd ../.. && PYTHONPATH=. python tests/browser/schedule_e2e_server.py',url:'http://127.0.0.1:8766/schedule',timeout:120000,reuseExistingServer:false}
});
