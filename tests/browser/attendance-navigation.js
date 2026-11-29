// Open the actual mobile menu before choosing a navigation item.
async function openAttendanceNavigation(page) {
  const menu=page.locator('#mobileMenu');
  if(await menu.isVisible() && await menu.getAttribute('aria-expanded')==='false') await menu.click();
}
module.exports={openAttendanceNavigation};
