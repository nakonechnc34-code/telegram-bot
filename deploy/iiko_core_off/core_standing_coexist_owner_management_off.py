"""Exact native-portal coexistence fence, no provider and no mutating Docker actions."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import hashlib,json,os,re,stat,struct
def need(x):
    if not x:raise ValueError("HOLD")
def enc(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def sha(x):return hashlib.sha256(enc(x)).hexdigest()
def pin(x):need(type(x)is str and re.fullmatch("[a-f0-9]{64}",x));return x
def ident(x):return pin(x)
def image(x):need(type(x)is str and re.fullmatch("sha256:[a-f0-9]{64}",x));return x
def utc(x):
    t=datetime.fromisoformat(x);need(t.utcoffset()==timedelta(0));return t
def safe_source(path,vault):
    p=Path(path);v=Path(vault)
    need(p.is_absolute() and p.resolve()==p and v.is_absolute() and v.resolve()==v)
    # No mount containing any core ledger, credential, policy or relay,
    # Docker control, host namespaces or host system tree even by ancestor.
    deny=(Path("/"),Path("/root"),Path("/mnt"),Path("/run"),Path("/var"),Path("/dev"),Path("/dev/shm"),Path("/var/lib"),Path("/var/lib/docker"),Path("/proc"),Path("/sys"),Path("/tmp"),Path("/var/tmp"),Path("/home"),Path("/opt"),Path("/usr"),Path("/etc"),Path("/boot"),Path("/media"),v)
    need(p not in deny and not any(p==x or x in p.parents for x in (Path("/proc"),Path("/sys"),Path("/var/lib/docker"),Path("/run"),Path("/dev")) if x!=Path("/dev") or not p.is_relative_to("/dev/shm")))
    need(not any(re.search(r"iiko|credential|admission|(?:^|[-_])core(?:$|[-_])|egress|docker\.sock",part,re.I) for part in p.parts))
    # Do not expose a parent of any protected namespace. Ordinary portal
    # subdirectories and app DB Unix-socket directory may be independently
    # approved, but not the vault root or any parent.
    need(not v.is_relative_to(p))
    return str(p)
PUBLIC_NAME="/wokker-owner-public-browser"
PUBLIC_UID=19001
PUBLIC_SOCKET_DIR=Path("/run/wokker-portal-public")
EMPLOYEE_NAME="/wokker-employee-public-browser"
EMPLOYEE_UID=19002
EMPLOYEE_SOCKET_DIR=Path("/run/wokker-employee-public")
EMPLOYEE_RUNTIME_SHA="a357cc3e42877798a7d1c04f494b5974034e81354440facce935c3ecaa0e2314"
EMPLOYEE_GUARD_SHA="881cb072a772cf3fac4bea1fe6ccbbf232c9a492d19f8a0c276edd1c12d6d9c5"
DURABLE_STATE=Path("/mnt/wokker-db-secure/employee-entry-durable-v1")
DURABLE_RUN=Path("/run/wokker-employee-durable-receipt")
DURABLE_UNIT=Path("/etc/systemd/system/wokker-employee-entry.service")
DURABLE_OPERATOR_SHA="8a606e9130e13c7890e3fa923b39df13422596f8b0cac9b906d48969719b6a85"
DURABLE_UNIT_SHA="971f1f958c26b7b204d9cd5cd8b44ba88831c9cf0fa9eb5081186d32bda17b7e"
DURABLE_RUNTIME_SHA="d2149358d6df7855d647615397bf0bbcb62179206738750e102e34b080f818f0"
DURABLE_GUARD_SHA="881cb072a772cf3fac4bea1fe6ccbbf232c9a492d19f8a0c276edd1c12d6d9c5"
DURABLE_OVERLAYS={"private_employee_launcher.py":"54afea3a0754ebe3fa1f04baee28820f4b6648fa51de8ba79bc1e393b70e96e8",
    "portal_pilot.py":"e1b661a5e6bb59252441abeec6a9833ff882ae57581c91f2c427a50ba857a328",
    "portal-pilot.js":"45e44df018fba1022719caccdfa423667d47f5910afdac0f69c4c5912e8dfb48",
    "portal-mobile.js":"aa57b8d742f710203307c4e42022abc1107987f44ae3829ec834bdbd6a525f63"}
DURABLE_FILES={
 "/run/public_employee_durable_runtime.py":("public_employee_durable_runtime.py",DURABLE_RUNTIME_SHA),
 "/run/public_proxy_guard_off.py":("public_proxy_guard_off.py",DURABLE_GUARD_SHA),
 "/app/deploy/closed_portal_owner_off/private_employee_launcher.py":("private_employee_launcher.py",DURABLE_OVERLAYS["private_employee_launcher.py"]),
 "/app/routes/portal_pilot.py":("portal_pilot.py",DURABLE_OVERLAYS["portal_pilot.py"]),
 "/app/frontend/portal-pilot.js":("portal-pilot.js",DURABLE_OVERLAYS["portal-pilot.js"]),
 "/app/frontend/portal-mobile.js":("portal-mobile.js",DURABLE_OVERLAYS["portal-mobile.js"])}
DURABLE_MOUNTS={"/mnt/wokker-db-secure/socket":False,"/run/wokker-employee-receipt":False,str(EMPLOYEE_SOCKET_DIR):True,
    **{x:False for x in DURABLE_FILES}}
SALES_STATE=Path("/mnt/wokker-db-secure/employee-sales-durable-v3")
SALES_RUN=Path("/run/wokker-employee-sales-durable-receipt-v3")
SALES_PREVIEW=Path("/mnt/wokker-db-secure/sales-employee-preview-v1")
SALES_DROP=Path("/etc/systemd/system/wokker-employee-entry.service.d/90-sales-preview.conf")
SALES_OPERATOR_SHA="2f53c185441295b2082d5f168051ed24b2f0c9d94da282bbe678c2c5c0f5f478"
SALES_DROP_SHA="f90965706f4800e90add0af4e1d0a08f7678ebf614c80339288f6bbfd0db58ce"
SALES_TRANSFER_SHA="cc3e5ca97d0208ecf54b135f09bf825fe4505f3ad7fb00d86bca2aba4f87230e"
SALES_SOURCES={
 "private_employee_launcher.py":"be9eac355d935ee4b9a4bc6b5c2299782218017ac6ca43afc213c6336e6a3066",
 "employee_sales_scope.py":"8677207b81ee583fca8f3a4769161c9d3a9a143314a208ea28afdb3e4976fc8e",
 "employee_sales_mount.py":"9f2df61f2e90342a05f8f7640818374522a693113801a6c6688a20f821a6550c",
 "employee_sales_directory.py":"ad5986452688f6e7c2b66661811562020ee5c2fc8088311782e697eba6d87d6f",
 "employee_sales_directory_peer.py":"fe55eca90a3843fd0cdef9f50f495da255148090e6fc700b8633b727eaa1f4c1",
 "public_employee_sales_durable_runtime.py":"805e891ca45d82d4e7b62c12e2a2f16812c0a97db3fcad861494e00c90d7bf36",
 "portal_pilot.py":"8888b10104744d00921268b87628164e5f06c926f864d40699e4a4fa127170bf",
 "sales_private_mount.py":"8b472957a9aa5a0e0515e03e9d186b73be18874cd98111a4c08b7765bc34e5ee",
 "Caddyfile.employee-sales-pilot":"ad0464b63ba8066f8d10d6764c67f72ace41e1f9b21523afe93587e091f8f52e"}
SALES_BASE_FILES={dst:v for dst,v in DURABLE_FILES.items() if v[0] not in ("private_employee_launcher.py","portal_pilot.py")}
SALES_NEW_FILES={"/run/public_employee_sales_durable_runtime.py":"public_employee_sales_durable_runtime.py","/app/routes/portal_pilot.py":"portal_pilot.py",
    **{"/app/deploy/closed_portal_owner_off/"+x:x for x in ("private_employee_launcher.py","employee_sales_scope.py","employee_sales_mount.py","employee_sales_directory.py","sales_private_mount.py")}}
SALES_MOUNTS={"/mnt/wokker-db-secure/socket":False,"/run/wokker-employee-sales-receipt":False,str(EMPLOYEE_SOCKET_DIR):True,
    str(SALES_PREVIEW):False,**{x:False for x in SALES_BASE_FILES},**{x:False for x in SALES_NEW_FILES}}
UI_STATE=Path("/mnt/wokker-db-secure/employee-sales-ui-overlay-v1")
UI_RUN=Path("/run/wokker-employee-sales-ui-overlay-receipt")
UI_FRESH=Path("/mnt/wokker-db-secure/sales-employee-preview-fresh-v1")
UI_EVIDENCE=Path("/mnt/wokker-db-secure/sales-fresh-materialization-evidence-v1")
UI_OPERATOR_SHA="9bf4f3c9a31c553121f8e7702c5c72a15527d82fb280717e7e4fa297d916b42a"
UI_DROP_SHA="ffc7e9f8aec7e378b390fcdb2d17239a5829096889e6a0388e9b6881462b4f88"
UI_SOURCES={"employee_sales_button_shadow.py":"1c16c8d1eada570067d5412950d2e9803866ccd56344196fa652a5934a8e3952","portal-module-launch-native-sales.js":"bbb7b0555758b5ef33f08005b36395a34434550e84c10bdaf1d846b394d2c03d","employee_sales_ui_mount.py":"d81edf0958c5067a038a20a40e9f75af13002cb17c198285a5697e8d905f68cc","sales_visual_preview.py":"c4a721de181fd226eb50d5cd4f37140960643ef90b1c11397428319ffcbe3997","public_employee_sales_ui_runtime.py":"75797bee9832d06f5013c4c3c5fd7e848a8a851261a5a8722acfb46d0f581912"}
UI_REPLACE={"/app/deploy/closed_portal_owner_off/employee_sales_mount.py":"employee_sales_ui_mount.py","/run/public_employee_sales_ui_runtime.py":"public_employee_sales_ui_runtime.py"}
UI_ADD={"/app/frontend/portal-module-launch.js":"portal-module-launch-native-sales.js","/app/deploy/closed_portal_owner_off/sales_visual_preview.py":"sales_visual_preview.py"}
UI_MOUNTS={k:v for k,v in SALES_MOUNTS.items() if k!="/run/public_employee_sales_durable_runtime.py"}
UI_MOUNTS.update({"/run/public_employee_sales_ui_runtime.py":False,**{x:False for x in UI_ADD},"/run/wokker-sales-ui-receipt":False,str(UI_FRESH):False})
ANDROID_STATE=Path("/mnt/wokker-db-secure/employee-android-overlay-v1")
ANDROID_RUN=Path("/run/wokker-employee-android-overlay-receipt")
ANDROID_CADDY=Path("/srv/wokker-maintenance/Caddyfile.public")
ANDROID_OPERATOR_SHA="e12f952b35b7aeea1a6ef14533961424f666710762eb026fb2f4207ff588b1cf"
ANDROID_DROP_SHA="3a18e97e5fc781b7c29cfefa60f3d0e249f84345fa6610af78c4bbd69d41a064"
ANDROID_CADDY_SHA="4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f"
ANDROID_SOURCES={"public_employee_android_runtime.py":"df487a19bde5a63c749f04782fb46c00af1adb49ea02d0b4e2dec7e4b9143efb",
 "android_existing_native_mount.py":"ecb16808137866982b74f33bc72ef3d1f7c2a85c0171084d842f598f3e084987",
 "public_employee_android_guard.py":"2ae051ab1c28c8c80d5b6ffa15c7445216f59a1cd97cdc48a0b791886c00178a",
 "Caddyfile.employee-android-pilot":"4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f",
 "wokker_native_token.py":"c0de2778e2174d75cc121008f3a002295963e3336191e97f2154e71afbc0f4ef"}
ANDROID_ADD={"/run/public_employee_android_runtime.py":"public_employee_android_runtime.py","/app/deploy/closed_portal_owner_off/android_existing_native_mount.py":"android_existing_native_mount.py","/app/deploy/closed_portal_owner_off/public_employee_android_guard.py":"public_employee_android_guard.py","/app/utils/wokker_native_token.py":"wokker_native_token.py"}
ANDROID_MOUNTS={**UI_MOUNTS,**{x:False for x in ANDROID_ADD},"/run/wokker-android-receipt":False}
GUEST_STATE=Path("/mnt/wokker-db-secure/employee-guest-held-web-v2")
GUEST_RUN=Path("/run/wokker-employee-guest-held-web-receipt")
GUEST_OPERATOR_SHA="1f07106becb34d77d460c897fced7ec47a8bd2f3525de52e72f276a784160e80"
GUEST_DROP_SHA="f719fc830ce205cd165b4dbd57e146295b8c1c2c60c6b282611aa12407ad084d"
GUEST_SOURCES={"portal-pilot.js":"b2514a968515ba7a0bc0e5117f0e2cbfc37d097997db7864bde20ff527a34848","portal-mobile.js":"e00870e7698f992d04136535c904a2b68fc2dbc15a24c47ed609331bb2d2198b","public_employee_guest_held_runtime.py":"279a6437fa998a3331f90e30cb2ed93ed05c8f4198a6a02855c3b4695230f3a3","android_existing_native_mount.py":"2dbe86f061aa896bc86923b28d3690e9e2410c43a8f1ad89acef9fd205eaceef"}
GUEST_REPLACE={"/app/frontend/portal-pilot.js":("portal-pilot.js",DURABLE_STATE),"/app/frontend/portal-mobile.js":("portal-mobile.js",DURABLE_STATE),"/app/deploy/closed_portal_owner_off/android_existing_native_mount.py":("android_existing_native_mount.py",ANDROID_STATE)}
GUEST_MOUNTS={**ANDROID_MOUNTS,"/run/public_employee_guest_held_runtime.py":False,"/run/wokker-guest-assets-receipt":False}
FULL_STATE=Path("/mnt/wokker-db-secure/employee-full-sales-web-v2")
FULL_COMBINED=Path("/mnt/wokker-db-secure/employee-combined-peer-composed-v1")
FULL_WORKER_STATE=Path("/mnt/wokker-db-secure/sales-full-reader-runtime-v2")
FULL_CURRENT=Path("/mnt/wokker-db-secure/sales-core-normalized-reader-v1")
HOTFIX_STATE=Path("/mnt/wokker-db-secure/employee-sales-realdictrow-hotfix-v1")
STATIC_STATE=Path("/mnt/wokker-db-secure/employee-sales-static-assets-hotfix-v1")
STATIC_DROP=Path("/etc/systemd/system/wokker-sales-full-web.service.d/91-immutable-static-assets.conf")
STATIC_DROP_SHA="58f881805910ec11df22fe653d53cd9497fa63e061a2fab8296746b5b22f44d1"
STATIC_OPERATOR_SHA="c8c46c3b4cac4d3d00e863314e9f5a14370a4f2c2ae806d7cf4bc509de5e19e2"
STATIC_RUNTIME_SHA="6e2f971f999d465923a6db9765205871dfc5e52b8a50fdc548203ad45c6dde7a"
STATIC_GATEWAY_SHA="848c6dff991cdef56d305c6d2328fbbe93664f87df7a53faf74cbbca78ead901"
STATIC_PINS={"native_gateway_public_assets.py":"45ff87451c17fef62c92385db1be6372ed14f7b3","public_employee_full_sales_sidecar_static_assets_runtime.py":"780f70e3bab33e725b7e6af20d55c611f5c11c62"}
HOTFIX_DROP=Path("/etc/systemd/system/wokker-sales-full-web.service.d/90-native-record-normalization.conf")
HOTFIX_DROP_SHA="a3c91a8f8bbe51c3679a3381bba2cb9bd4b2b2ac7069c46eb809ac15dd117ebd"
HOTFIX_OPERATOR_SHA="22de0e68ca8c075b4c4255ebd5ab76e8127eb2156c0cee3f63c0edbdac968a2c"
HOTFIX_RUNTIME_SHA="118ec69f885a5acfffb12ae27de29b04f6c7bdf7115d074b1ebb7146f23f7874"
HOTFIX_GATEWAY_SHA="680da2b4323bf6c55477bfd200f3d461dc9c651570e01e812ffc9cae6a2af384"
HOTFIX_PINS={"native_gateway.py":"3d116b0834827e786c8fa3875e69ac01e2da0720","public_employee_full_sales_sidecar_realdictrow_runtime.py":"487f56a2f64664596d74cec3b7013342ca90e2fa"}
EMERGENCY_STATE=Path("/mnt/wokker-db-secure/employee-primary-composed-emergency-v1")
EMERGENCY_RUNTIME="/run/public_employee_guest_composed_runtime.py"
EMERGENCY_GUARD_SHA="acdca0f12aa29db39c711568e6fe42665b69072ee2433afca87cdb9eb4a34a05"
EMERGENCY_OPERATOR_SHA="206493cbd873fa574278211e30fb82eb39fc002e4799ae06d036ad8120480296"
EMERGENCY_RUNTIME_SHA="9c187b95d310f9933e91eabafab90559c9b934b63d153724faa3099d564b0753"
EMERGENCY_DROP_SHA="ff7ce862d588bf717fd0c09025a2d67013eefc3d976451958a5334c05e171677"
EMERGENCY_PINS={"emergency_primary_restart_guard.py":"7a6019f5e7e42fa939e74c9dd36af28fae5f00a8","public_employee_guest_composed_runtime.py":"32ae04735f02a0b889a0f992692a479f1b275633"}
FULL_SIDE_SOCKET=Path("/run/wokker-sales-full-web")
FULL_READER_SOCKET=Path("/run/wokker-sales-full-reader")
FULL_SIDE_NAME="/wokker-sales-full-web"
FULL_READER_NAME="/wokker-sales-full-reader-private"
FULL_OPERATOR_SHA="abc3600aac65931fc5cd0199fe9128c09bbe4a31b1660d29da7a4e6bf81761fc"
FULL_ENTRY_SHA="e208505cb7c00ef66d532484f220ff9599e2e3aa24e6d23352d478038fafb82e"
FULL_CADDY_SHA="9f2c698aabd240b1a637b5903c296aa219b340ec78782b76ffdc662ac040d3c2"
FULL_DROP_SHA="1b5528d7c059879011d98b2f7d3382747ca9e9e2541c42ebf84d0db46135059a"
PANEL_STATE=Path("/mnt/wokker-db-secure/employee-owner-management-v1")
PANEL_RUNTIME="/run/public_employee_management_runtime.py"
PANEL_SOURCE="/run/wokker-portal-management-source-v1"
PANEL_STATUS="/run/wokker-portal-management-status-v1"
PANEL_MOUNTS={PANEL_RUNTIME:str(PANEL_STATE/"profile-source/public_employee_management_runtime.py"),PANEL_SOURCE:str(PANEL_STATE/"owner-source"),PANEL_STATUS:PANEL_STATUS}
PANEL_SOURCE_BLOBS={"Caddyfile.old-exact":"5b7413de5399a15876b4397d395f9e521ef1cab6","public_employee_management_runtime.py":"c70333252b7ffda9e46bee285fc1ae4497b5a9d5","owner_management_status_donor.py":"031eef833b9f7602b056b0952cf57b53d74dccf7","admin_management_status.py":"077033bd6ba720cc16d98a2daf6733317ca86d88","admin_management_metrics_schema.py":"6e24c93250730fceb6ae9211cb670e64930885f5","admin_management_metrics_export_off.py":"2aa5c56d892ee5b1c671d3941d8c37609d2b6305","management.html":"0158bd0ac2e8eef26a7d534e46a9dabd344bb9b0","management.css":"7c6e453d998753c2a7588769e04565decd17c6d1","management.js":"514dbcddb8ab572b952b5369abcd40c4d01bbce7","Caddyfile.employee-management":"74304fdd29cf104620edc65231dfd4f9ff05dc55"}
PANEL_OPS_BLOBS={"management_profile_review.py":"8e8540d52afcd30938fd6066dfaa006853d0e283","management_primary_restart_guard.py":"dd82ae5547b5f26402b2b453a318b008da6574d3","management_sales_supervisor.py":"a3b8d839edf26bf4733eb06d9a236e68232c5fdc"}
PANEL_GUARD_SHA="273ddd0513721035ff82b786ccbc28195640d2342b698e4c59679bf33f833bb1"
PANEL_RELEASE_SHA="3fd01cf63faa08c01ad81a18b5cb96aafc7131b1f31626861b6c56fc5b8efb8d"
PANEL_SUP_SHA="788400828ba60715da460e134df003bce93c7ac0c0413be3fa9309c235f65a53"
PANEL_RUNTIME_SHA="c8931c02187f97930fe504c6624e673743c4c7be9cfbee43e435aa6b877676d9"
PANEL_DROP_SHA="af861a28f59084f8e2ce2bb6b6021596841f2269e7822298f7b8356c47c72290"
PANEL_CADDY_SHA="d6e3fed10461ab9924b2abd0237a7f1b67de390da8ee49e4d051a3eb0aec7acd"
PANEL_SIDE_DROP=Path("/etc/systemd/system/wokker-sales-full-web.service.d/92-owner-management-composition.conf")
PANEL_WORK_DROP=Path("/etc/systemd/system/wokker-sales-full-reader-supervisor.service.d/92-owner-management-composition.conf")
PANEL_EXPORT_UNIT=Path("/etc/systemd/system/wokker-owner-management-projection.service")
PANEL_TIMER=Path("/etc/systemd/system/wokker-owner-management-projection.timer")
PANEL_SIDE_DROP_SHA="5da1bca321559a8f10b91a80d825ddcb5d5b9d4de37c2a2800799cb200dacd4b"
PANEL_WORK_DROP_SHA="775ae0a4f56a356fa734807e26bab46a2ba1ebadb278e31f33675c671c2c5acd"
PANEL_EXPORT_SHA="913b6e03b9a1d329bd415901012105fff8c5f5bcf0178a7b97bc9e1331fab567"
PANEL_TIMER_SHA="b777f3cb628f06bad59f15b4d3e568b4d1e4869a6f6ee469d7a7094a580797e1"

FULL_COMBINED_DROP_SHA="1bdf88306feac538d6a13d44dbd57bd9b9baa2e6cdfe4bbef52faf1fb146ab35"
FULL_COMBINED_SHA="1715dcfde5e1bc1c04b10c393a09f220e4fd9edca9ed5803201c0451c43013b1"
FULL_SHADOW_SHA="f4c18af8770d9b007ea701261c75b8629d91c45c55d42b425fb45ed9c80f6399"
FULL_SIDE_SOURCE={"/run/full_sales_portal_mount.py":("shadow-source/full_sales_portal_mount.py"),"/run/full_sales_launcher.py":"shadow-source/full_sales_launcher.py","/run/public_employee_full_sales_runtime.py":"public_employee_full_sales_sidecar_runtime.py","/app/deploy/closed_portal_owner_off/sales_original_frontend.py":"shadow-source/sales_original_frontend.py","/app/deploy/closed_portal_owner_off/sales_original_readonly_guard.js":"shadow-source/sales_original_readonly_guard.js","/run/sales_full_sidecar_paths.py":"sales_full_sidecar_paths.py"}
FULL_SIDE_EXTRA={**{k:False for k in FULL_SIDE_SOURCE},"/run/sales-full-portal-code":False,"/run/sales-full-portal-proof":False,str(FULL_READER_SOCKET):False}
FULL_SIDE_MOUNTS={k:v for k,v in GUEST_MOUNTS.items() if k!=str(EMPLOYEE_SOCKET_DIR)}
FULL_SIDE_MOUNTS.update({str(FULL_SIDE_SOCKET):True,**FULL_SIDE_EXTRA})
FULL_READER_MOUNTS={"/worker-code":False,"/sales-legacy-source":False,"/run/sales-full-reader-proof":False,"/mnt/wokker-db-secure/socket":False,str(FULL_READER_SOCKET):True,"/sales-core-normalized-reader":False}
FULL_PINS={"public_employee_full_sales_sidecar_runtime.py":"8e4459ee7bbddc66c580ee04e889ddc8d020afc9","sales_full_sidecar_paths.py":"9f13e238218b869047002ef033a7c436684a670c","Caddyfile.employee-full-sales-sidecar":"5b7413de5399a15876b4397d395f9e521ef1cab6","full_sales_entry_restart_guard.py":"43e3ce8fe5d4c10cdaf7529f1af735df8b29b969","full_sales_web_shadow_off.py":"78d1fdf2175789c807bc3afbb2d982c077ab39af","public_employee_guest_composed_runtime.py":"32ae04735f02a0b889a0f992692a479f1b275633"}
FULL_SHADOW_PINS={"full_sales_portal_mount.py":"b03ac886b890cb2a894ce1a7f531bb428be8832e","full_sales_launcher.py":"c1d2c97025ea0004fbccd5dc4e185b78907cf1d1","public_employee_full_sales_runtime.py":"fc1ff0dd91e4ba9051f31e7aebcfd64e27cc9307","sales_original_frontend.py":"066db1f822e440ed2553d919554c3a1a69a4ca63","sales_original_readonly_guard.js":"b18930539f0472bb7e1c44721021d91f9032fe13","Caddyfile.employee-full-sales-pilot":"81f2b906de027b6857973a9d52cd474120b7e104"}
FULL_HELPER_PINS={"stage_full_worker_off.py":"4fd2e962bca9bad1c6ac71e676934c46d0831ced","start_full_worker_private_off.py":"5f308d1bdf04fc13086543e3d4dc6ccc28d1825e","sales_full_peer_review.py":"e65dac269ce6f157df0ab7185777c1deef1fa67d"}
FULL_CODE_PINS={"private_reader_runtime.py":"9a05b875b00f6a2c39ace61070584b1cf5461158","legacy_reader.py":"a727d0fc09dc79738fed6d8f473bea455f40fc87","native_gateway.py":"01b0f85bc14f94cb9d8e1e5ca59ce15861adef6c","current_source.py":"cf109044f0102de761fe3f60a06eaf79fa0d0ad7"}
FULL_LEGACY_PINS={"routes/sales.py":"d29060a774063cb0bf527de81c485b2f58ceb233","routes/sales_rating_board.py":"21c9a928c0617a1fbb49bfe74964e83c57f08446","utils/sales_directory.py":"01113ef532c1aeac37f167ca8fd23f9d9deb54e5","utils/sales_check_values.py":"8b77e67de3e1742484b6c03f986487cc696c05ef","utils/sales_executive_compact.py":"c7288d80cb1b059a90aade99cf2a3b433767d146","utils/sales_hourly_plan.py":"0e4fa298e4380d461df0c5d61f44b376a89fa6de","utils/sales_restaurant_status.py":"52a2d7112f28cfcf36e423a3676f825ee8b6c28d","utils/iiko_rating_worker.py":"d101a11b50e1ce92ee366024c6d2b6c4b62932f3","utils/iiko_sales_worker.py":"9fafa8af809d14f0ad05edcd2a05696b3df97922","utils/sales_product_rating.py":"4cb1f66db16c94b592081715789182aceffd6ed4","utils/sales_monthly_plan.py":"95428c9e471db64b83cf5743fff60f25def714b1"}
FULL_HIST_SHA="6494733ac15bfdf4a2d53b64e2bf592dcad0d8eeab4ad71164ecf94f275c0a2b"
FULL_SIDE_UNIT=Path("/etc/systemd/system/wokker-sales-full-web.service")
FULL_READER_UNIT=Path("/etc/systemd/system/wokker-sales-full-reader-supervisor.service")
PUBLIC_NAMES={PUBLIC_NAME,EMPLOYEE_NAME}
EMPLOYEE_MOUNTS={
 "/mnt/wokker-db-secure/socket":False,
 "/run/wokker-employee-receipt":False,
 str(EMPLOYEE_SOCKET_DIR):True,
 "/run/public_employee_runtime.py":False,
 "/run/public_proxy_guard_off.py":False}
PUBLIC_MOUNTS={
 "/mnt/wokker-db-secure/socket":False,
 "/run/wokker-owner-receipt":False,
 "/run/wokker-public-receipt":False,
 str(PUBLIC_SOCKET_DIR):True,
 "/run/public_owner_runtime.py":False,
 "/run/public_proxy_guard_off.py":False}
def acl(uid,owner,peer):
    return struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,n) for tag,perm,n in (
      (1,owner,0xffffffff),(2,peer,uid),(4,0,0xffffffff),(16,peer,0xffffffff),(32,0,0xffffffff)))
def public_socket_proof(mounts):
    # #1087 owner-only public reverse proxy: the one writable host path
    # is the exact dedicated socket directory, never general /run.
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==PUBLIC_MOUNTS and len(binds)==6
         and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds}
    need(src[str(PUBLIC_SOCKET_DIR)]==str(PUBLIC_SOCKET_DIR)
         and src["/mnt/wokker-db-secure/socket"]=="/mnt/wokker-db-secure/socket")
    receipt=Path(src["/run/wokker-public-receipt"]);d=receipt.lstat()
    need(stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==PUBLIC_UID and stat.S_IMODE(d.st_mode)==0o750)
    file=receipt/"public.json";fd=os.open(file,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==PUBLIC_UID
             and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1 and 0<m.st_size<=16384)
        raw=f.read(16385);need(len(raw)==m.st_size)
    x=json.loads(raw);need(x["format"]=="WOKKER_OWNER_PUBLIC_BROWSER_PILOT_V1"
       and x["mode"]=="OWNER_LOGIN_ONLY_PUBLIC_HTTPS" and x["runtime_uid"]==x["runtime_gid"]==PUBLIC_UID
       and x["public_ingress"] is True and x["sales_public"] is x["module_writes"] is False
       and utc(x["created_at"])<=datetime.now(timezone.utc)<utc(x["expires_at"])<=utc(x["created_at"])+timedelta(minutes=20)
       and pin(x["public_approval_pin"]))
    proxy=x["proxy_uid"];need(type(proxy)is int and 0<proxy<2**32-1 and proxy!=PUBLIC_UID)
    p=PUBLIC_SOCKET_DIR;d=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==PUBLIC_UID and stat.S_IMODE(d.st_mode)==0o710
         and os.getxattr(p,"system.posix_acl_access")==acl(proxy,7,1))
    sock=p/"portal.sock";s=sock.lstat()
    need(set(y.name for y in p.iterdir())=={"portal.sock"} and stat.S_ISSOCK(s.st_mode)
         and s.st_uid==s.st_gid==PUBLIC_UID and stat.S_IMODE(s.st_mode)==0o660
         and os.getxattr(sock,"system.posix_acl_access")==acl(proxy,6,6))
    return dict(receipt_sha256=hashlib.sha256(raw).hexdigest(),directory_device=d.st_dev,directory_inode=d.st_ino,
        socket_device=s.st_dev,socket_inode=s.st_ino,acl_sha256=hashlib.sha256(acl(proxy,7,1)+acl(proxy,6,6)).hexdigest())

def read_root_public(path,mode,limit=16384):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==0
           and stat.S_IMODE(m.st_mode)==mode and m.st_nlink==1 and 0<m.st_size<=limit)
        raw=f.read(limit+1);need(len(raw)==m.st_size);return raw
def employee_socket_proof(mounts,expected_image):
    """#1095 entry-only, independently approved exact applied receipt.

    Do not open the employee public.json: it contains an unrelated session
    secret. The root operator's nonsecret applied receipt pins its digest;
    current root-owned RO file metadata is bound in the immutable profile.
    """
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==EMPLOYEE_MOUNTS and len(binds)==5
         and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds}
    need(src[str(EMPLOYEE_SOCKET_DIR)]==str(EMPLOYEE_SOCKET_DIR)
         and src["/mnt/wokker-db-secure/socket"]=="/mnt/wokker-db-secure/socket")
    rdir=Path(src["/run/wokker-employee-receipt"]);d=rdir.lstat();outer=rdir.parent.lstat()
    need(rdir.name=="public-receipt" and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==EMPLOYEE_UID
         and stat.S_IMODE(d.st_mode)==0o750 and stat.S_ISDIR(outer.st_mode) and outer.st_uid==0 and stat.S_IMODE(outer.st_mode)==0o700)
    # Exact nonsecret applied result created by #1095 only after its HTTPS
    # anonymous/no-Sales and Unix socket verification.
    raw=read_root_public(rdir.parent/"applied.json",0o600);x=json.loads(raw)
    need(set(x)==set("format plan_pin approval_pin image_id expires_at public_scope peer_receipt_sha256 public_receipt_sha256 socket_device socket_inode".split())
         and x["format"]=="WOKKER_EMPLOYEE_PUBLIC_BROWSER_APPLIED_V1"
         and x["public_scope"]=="EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES" and x["image_id"]==expected_image
         and datetime.now(timezone.utc)<utc(x["expires_at"])<=datetime.now(timezone.utc)+timedelta(minutes=20)
         and all(pin(x[k]) for k in ("plan_pin","approval_pin","peer_receipt_sha256","public_receipt_sha256")))
    secret_receipt=rdir/"public.json";m=secret_receipt.lstat()
    need(secret_receipt.resolve()==secret_receipt and stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==EMPLOYEE_UID
         and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1 and 0<m.st_size<16000)
    # Only public source files (never secret receipt contents) hashed.
    need(hashlib.sha256(read_root_public(src["/run/public_employee_runtime.py"],0o444,1000000)).hexdigest()==EMPLOYEE_RUNTIME_SHA
         and hashlib.sha256(read_root_public(src["/run/public_proxy_guard_off.py"],0o444,1000000)).hexdigest()==EMPLOYEE_GUARD_SHA)
    p=EMPLOYEE_SOCKET_DIR;d=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o710)
    da=os.getxattr(p,"system.posix_acl_access");need(len(da)==44)
    tag,perm,proxy=struct.unpack_from("<HHI",da,12)
    need(tag==2 and perm==1 and 0<proxy<2**32-1 and proxy!=EMPLOYEE_UID and da==acl(proxy,7,1))
    sock=p/"portal.sock";s=sock.lstat();sa=os.getxattr(sock,"system.posix_acl_access")
    need(set(y.name for y in p.iterdir())=={"portal.sock"} and stat.S_ISSOCK(s.st_mode)
         and s.st_uid==s.st_gid==EMPLOYEE_UID and stat.S_IMODE(s.st_mode)==0o660 and sa==acl(proxy,6,6)
         and (s.st_dev,s.st_ino)==(x["socket_device"],x["socket_inode"]))
    return dict(applied_sha256=hashlib.sha256(raw).hexdigest(),receipt_digest_from_applied=x["public_receipt_sha256"],
        receipt_metadata=[m.st_dev,m.st_ino,m.st_mtime_ns,m.st_size],directory_device=d.st_dev,directory_inode=d.st_ino,
        socket_device=s.st_dev,socket_inode=s.st_ino,acl_sha256=hashlib.sha256(da+sa).hexdigest())
def durable_employee_socket_proof(mounts,expected_image,expected_id):
    """Exact #1098 durable entry; never open either secret-bearing receipt."""
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==DURABLE_MOUNTS and len(binds)==9
         and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds}
    need(src["/mnt/wokker-db-secure/socket"]=="/mnt/wokker-db-secure/socket"
         and src[str(EMPLOYEE_SOCKET_DIR)]==str(EMPLOYEE_SOCKET_DIR)
         and src["/run/wokker-employee-receipt"]==str(DURABLE_RUN)
         and all(src[dst]==str(DURABLE_STATE/name) for dst,(name,_) in DURABLE_FILES.items()))
    ds=DURABLE_STATE.lstat();dr=DURABLE_RUN.lstat()
    need(DURABLE_STATE.resolve()==DURABLE_STATE and stat.S_ISDIR(ds.st_mode) and ds.st_uid==0
         and stat.S_IMODE(ds.st_mode)==0o700 and DURABLE_RUN.resolve()==DURABLE_RUN and stat.S_ISDIR(dr.st_mode)
         and dr.st_uid==0 and dr.st_gid==EMPLOYEE_UID and stat.S_IMODE(dr.st_mode)==0o750)
    sr=read_root_public(DURABLE_STATE/"state.json",0o600);state=json.loads(sr);plan=state["plan"]
    need(set(state)=={"format","plan","plan_pin","approval_pin"} and state["format"]=="WOKKER_EMPLOYEE_DURABLE_ENTRY_STATE_V1"
         and state["plan_pin"]==hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(",",":")).encode()).hexdigest()
         and pin(state["approval_pin"]) and plan["format"]=="WOKKER_EMPLOYEE_DURABLE_ENTRY_REVIEW_V1"
         and plan["scope"]=="DURABLE_EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES_NO_MODULE_WRITES"
         and plan["image_id"]==expected_image and plan["operator_sha256"]==DURABLE_OPERATOR_SHA
         and plan["unit_sha256"]==DURABLE_UNIT_SHA and plan["runtime_source_sha256"]==DURABLE_RUNTIME_SHA
         and plan["guard_source_sha256"]==DURABLE_GUARD_SHA and plan["overlay_source_sha256"]==DURABLE_OVERLAYS
         and plan["owner_attested_successful_employee_login"] is plan["session_continuity"] is True
         and plan["sales_public"] is plan["module_writes"] is False)
    ar=read_root_public(DURABLE_STATE/"applied.json",0o600);ap=json.loads(ar)
    need(set(ap)=={"format","plan_pin","session_continuity_preserved","sales_public","module_writes","checked_at"}
         and ap["format"]=="WOKKER_EMPLOYEE_DURABLE_ENTRY_APPLIED_V1" and ap["plan_pin"]==state["plan_pin"]
         and ap["session_continuity_preserved"] is True and ap["sales_public"] is ap["module_writes"] is False
         and utc(ap["checked_at"])<=datetime.now(timezone.utc))
    rr=read_root_public(DURABLE_RUN/"ready.json",0o600);ready=json.loads(rr)
    need(set(ready)=={"plan_pin","container_id","socket_device","socket_inode"}
         and ready["plan_pin"]==state["plan_pin"] and ready["container_id"]==expected_id)
    need(hashlib.sha256(read_root_public(DURABLE_STATE/"employee_durable_operator.py",0o600,1000000)).hexdigest()==DURABLE_OPERATOR_SHA
         and hashlib.sha256(read_root_public(DURABLE_UNIT,0o644,100000)).hexdigest()==DURABLE_UNIT_SHA
         and all(hashlib.sha256(read_root_public(DURABLE_STATE/name,0o444,1000000)).hexdigest()==sha0 for _,(name,sha0) in DURABLE_FILES.items()))
    # RUN/public.json and STATE/pilot-public.json hold session secrets.
    # Check only attached RO receipt metadata; never open either file.
    secret=DURABLE_RUN/"public.json";m=secret.lstat()
    need(secret.resolve()==secret and stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==EMPLOYEE_UID
         and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1 and 0<m.st_size<16000)
    p=EMPLOYEE_SOCKET_DIR;d=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o710)
    da=os.getxattr(p,"system.posix_acl_access");need(len(da)==44)
    tag,perm,proxy=struct.unpack_from("<HHI",da,12)
    need(tag==2 and perm==1 and 0<proxy<2**32-1 and proxy!=EMPLOYEE_UID and da==acl(proxy,7,1))
    sock=p/"portal.sock";s=sock.lstat();sa=os.getxattr(sock,"system.posix_acl_access")
    need(set(y.name for y in p.iterdir())=={"portal.sock"} and stat.S_ISSOCK(s.st_mode)
         and s.st_uid==s.st_gid==EMPLOYEE_UID and stat.S_IMODE(s.st_mode)==0o660 and sa==acl(proxy,6,6)
         and (s.st_dev,s.st_ino)==(ready["socket_device"],ready["socket_inode"]))
    return dict(state_sha256=hashlib.sha256(sr).hexdigest(),applied_sha256=hashlib.sha256(ar).hexdigest(),
        ready_sha256=hashlib.sha256(rr).hexdigest(),receipt_metadata=[m.st_dev,m.st_ino,m.st_mtime_ns,m.st_size],
        directory_device=d.st_dev,directory_inode=d.st_ino,socket_device=s.st_dev,socket_inode=s.st_ino,
        acl_sha256=hashlib.sha256(da+sa).hexdigest())
def sales_employee_socket_proof(mounts,expected_image,expected_id,overlay=False,android=False,guest=False,full=False,emergency=False):
    """Exact #1107 V3 read-only scoped stale preview; no provider credentials.

    Never open auth.json, historical pilot-public.json, or preview.json
    containing employee session secret / financial rows. Exact operator
    approval and runtime receipts pin these contents; current RO metadata
    detects replacements, while the actual runtime verifies its digest.
    """
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==SALES_MOUNTS and len(binds)==15
      and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds}
    need(src["/mnt/wokker-db-secure/socket"]=="/mnt/wokker-db-secure/socket"
      and src[str(EMPLOYEE_SOCKET_DIR)]==str(EMPLOYEE_SOCKET_DIR)
      and src["/run/wokker-employee-sales-receipt"]==str(SALES_RUN)
      and src[str(SALES_PREVIEW)]==str(SALES_PREVIEW)
      and all(src[dst]==str(DURABLE_STATE/name) for dst,(name,_) in SALES_BASE_FILES.items())
      and all(src[dst]==str(SALES_STATE/name) for dst,name in SALES_NEW_FILES.items()))
    for p in (DURABLE_STATE,SALES_STATE):
        d=p.lstat();need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and stat.S_IMODE(d.st_mode)==0o700)
    for p in (SALES_RUN,SALES_PREVIEW):
        d=p.lstat();need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o750)
    sr=read_root_public(SALES_STATE/"state.json",0o600);state=json.loads(sr);plan=state["plan"]
    need(set(state)=={"format","plan","plan_pin","approval_pin"} and state["format"]=="WOKKER_EMPLOYEE_SALES_DURABLE_STATE_V1"
      and state["plan_pin"]==sha(plan) and pin(state["approval_pin"])
      and plan["format"]=="WOKKER_EMPLOYEE_SALES_DURABLE_REVIEW_V1"
      and plan["scope"]=="DURABLE_NATIVE_EMPLOYEE_SCOPED_STALE_REVENUE_ONLY_DIRECTORY_PEER_NO_BUSINESS_WRITES"
      and plan["base_image_id"]==expected_image and plan["operator_sha256"]==SALES_OPERATOR_SHA
      and plan["shadow_only"] is False and plan["source_sha256"]==SALES_SOURCES and plan["dropin_sha256"]==SALES_DROP_SHA
      and plan["source_transfer_sha256"]==SALES_TRANSFER_SHA and plan["public_ingress"] is plan["sales_public"] is plan["session_continuity"] is True
      and plan["metrics_qualified"] is plan["historical_peer_enabled"] is plan["business_writes"] is False
      and plan["directory_role"]=="wokker_native_employee_sales_directory" and plan["directory_columns"]=="key,name,force_status,territory_manager_id")
    base=read_root_public(DURABLE_STATE/"state.json",0o600);bs=json.loads(base);bp=bs["plan"]
    need(hashlib.sha256(base).hexdigest()==plan["base_state_sha256"] and bs["plan_pin"]==plan["base_plan_pin"]
      and bs["format"]=="WOKKER_EMPLOYEE_DURABLE_ENTRY_STATE_V1" and bp["scope"]=="DURABLE_EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES_NO_MODULE_WRITES"
      and bp["image_id"]==expected_image and bp["sales_public"] is bp["module_writes"] is False)
    ar=read_root_public(SALES_STATE/"applied.json",0o600);ap=json.loads(ar)
    need(set(ap)=={"format","plan_pin","session_continuity_preserved","publication_allowed","metrics_qualified","historical_peer_enabled","business_writes","checked_at"}
      and ap["format"]=="EMPLOYEE_SALES_DURABLE_PREVIEW_APPLIED_V1" and ap["plan_pin"]==state["plan_pin"]
      and ap["session_continuity_preserved"] is True
      and ap["publication_allowed"] is ap["metrics_qualified"] is ap["historical_peer_enabled"] is ap["business_writes"] is False
      and utc(ap["checked_at"])<=datetime.now(timezone.utc))
    peer=read_root_public(SALES_STATE/"directory-peer-applied.json",0o600);p=json.loads(peer)
    need(p==dict(format="EMPLOYEE_SALES_DIRECTORY_PEER_APPLIED_V1",plan_pin=state["plan_pin"],role=plan["directory_role"],
       hba_after=plan["hba_after"],ident_after=plan["ident_after"],roster_sha256=plan["directory_roster_sha256"],no_business_writes=True))
    rr=read_root_public(SALES_RUN/"ready.json",0o600);ready=json.loads(rr)
    need(set(ready)=={"plan_pin","container_id","socket_device","socket_inode"} and ready["plan_pin"]==state["plan_pin"] and ready["container_id"]==expected_id)
    need(hashlib.sha256(read_root_public(SALES_STATE/"employee_sales_durable_operator.py",0o600,1000000)).hexdigest()==SALES_OPERATOR_SHA
      and hashlib.sha256(read_root_public(SALES_DROP,0o644,100000)).hexdigest()==(EMERGENCY_DROP_SHA if emergency else PANEL_DROP_SHA if full else GUEST_DROP_SHA if guest else ANDROID_DROP_SHA if android else UI_DROP_SHA if overlay else SALES_DROP_SHA)
      and hashlib.sha256(read_root_public(DURABLE_STATE/"employee_durable_operator.py",0o600,1000000)).hexdigest()==DURABLE_OPERATOR_SHA
      and hashlib.sha256(read_root_public(DURABLE_UNIT,0o644,100000)).hexdigest()==DURABLE_UNIT_SHA
      and all(hashlib.sha256(read_root_public(DURABLE_STATE/name,0o444,1000000)).hexdigest()==v for name,v in SALES_BASE_FILES.values())
      and all(hashlib.sha256(read_root_public(SALES_STATE/name,0o444,1000000)).hexdigest()==v for name,v in SALES_SOURCES.items()))
    def meta(path,limit):
        m=path.lstat();need(path.resolve()==path and stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==EMPLOYEE_UID
          and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1 and 0<m.st_size<limit)
        return [m.st_dev,m.st_ino,m.st_mtime_ns,m.st_size]
    # auth and preview are deliberately metadata only.
    auth_meta=meta(SALES_RUN/"auth.json",16000);preview_meta=meta(SALES_PREVIEW/"preview.json",2000000)
    sales_file=SALES_RUN/"sales.json";sales_meta=meta(sales_file,16000)
    sales_raw=read_root_public(sales_file,0o440,16000);x=json.loads(sales_raw)
    need(set(x)==set("format mode runtime_uid runtime_gid auth_entry_receipt_sha256 directory_peer_receipt_sha256 preview_path preview_sha256 transfer_receipt_sha256 public_approval_pin release_plan_pin caddy_config_sha256 runtime_source_sha256 created_at public_ingress sales_public metrics_qualified business_writes historical_peer_enabled".split())
      and x["format"]=="WOKKER_EMPLOYEE_SALES_DURABLE_PREVIEW_V1" and x["mode"]=="EXISTING_NATIVE_EMPLOYEE_SCOPED_REVENUE_DURABLE"
      and x["runtime_uid"]==x["runtime_gid"]==EMPLOYEE_UID and x["release_plan_pin"]==state["plan_pin"]
      and x["public_approval_pin"]==state["approval_pin"] and x["directory_peer_receipt_sha256"]==hashlib.sha256(peer).hexdigest()
      and x["preview_path"]==str(SALES_PREVIEW/"preview.json") and x["preview_sha256"]==plan["preview_sha256"]
      and x["transfer_receipt_sha256"]==SALES_TRANSFER_SHA and x["caddy_config_sha256"]==plan["new_caddy_sha256"]
      and x["runtime_source_sha256"]==SALES_SOURCES["public_employee_sales_durable_runtime.py"]
      and pin(x["auth_entry_receipt_sha256"]) and utc(x["created_at"])<=datetime.now(timezone.utc)
      and x["public_ingress"] is x["sales_public"] is True
      and x["metrics_qualified"] is x["business_writes"] is x["historical_peer_enabled"] is False)
    p=EMPLOYEE_SOCKET_DIR;d=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o710)
    da=os.getxattr(p,"system.posix_acl_access");need(len(da)==44)
    tag,perm,proxy=struct.unpack_from("<HHI",da,12)
    need(tag==2 and perm==1 and 0<proxy<2**32-1 and proxy!=EMPLOYEE_UID and da==acl(proxy,7,1))
    sock=p/"portal.sock";s=sock.lstat();sa=os.getxattr(sock,"system.posix_acl_access")
    need(set(y.name for y in p.iterdir())=={"portal.sock"} and stat.S_ISSOCK(s.st_mode)
      and s.st_uid==s.st_gid==EMPLOYEE_UID and stat.S_IMODE(s.st_mode)==0o660 and sa==acl(proxy,6,6)
      and (s.st_dev,s.st_ino)==(ready["socket_device"],ready["socket_inode"]))
    return dict(state_sha256=hashlib.sha256(sr).hexdigest(),applied_sha256=hashlib.sha256(ar).hexdigest(),
      ready_sha256=hashlib.sha256(rr).hexdigest(),sales_receipt_sha256=hashlib.sha256(sales_raw).hexdigest(),
      auth_metadata=auth_meta,preview_metadata=preview_meta,sales_metadata=sales_meta,
      directory_device=d.st_dev,directory_inode=d.st_ino,socket_device=s.st_dev,socket_inode=s.st_ino,
      acl_sha256=hashlib.sha256(da+sa).hexdigest())

def ui_employee_socket_proof(mounts,expected_image,expected_id,android=False,guest=False,full=False,emergency=False):
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==UI_MOUNTS and len(binds)==19
         and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds}
    need(src["/run/wokker-sales-ui-receipt"]==str(UI_RUN) and src[str(UI_FRESH)]==str(UI_FRESH)
         and all(src[dst]==str(UI_STATE/name) for dst,name in {**UI_REPLACE,**UI_ADD}.items()))
    normalized=[]
    for x in mounts:
        dst=x["destination"]
        if dst in (*UI_ADD,"/run/wokker-sales-ui-receipt",str(UI_FRESH)):continue
        if dst=="/run/public_employee_sales_ui_runtime.py":x=dict(x,destination="/run/public_employee_sales_durable_runtime.py",source=str(SALES_STATE/"public_employee_sales_durable_runtime.py"))
        elif dst=="/app/deploy/closed_portal_owner_off/employee_sales_mount.py":x=dict(x,source=str(SALES_STATE/"employee_sales_mount.py"))
        normalized.append(x)
    prior=sales_employee_socket_proof(normalized,expected_image,expected_id,overlay=True,android=android,guest=guest,full=full,emergency=emergency)
    for p in (UI_STATE,UI_EVIDENCE):
        d=p.lstat();need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and stat.S_IMODE(d.st_mode)==0o700)
    for p in (UI_RUN,UI_FRESH):
        d=p.lstat();need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o750)
    sr=read_root_public(UI_STATE/"state.json",0o600);s=json.loads(sr);plan=s["plan"]
    need(set(s)=={"format","plan","plan_pin","approval_pin"} and s["format"]=="WOKKER_NATIVE_SALES_UI_OVERLAY_STATE_V1"
      and s["plan_pin"]==sha(plan) and pin(s["approval_pin"]) and plan["format"]=="WOKKER_NATIVE_SALES_UI_OVERLAY_REVIEW_V1"
      and plan["scope"]=="NATIVE_SALES_UI_GET_AND_SCOPED_VISUAL_SAME_SESSION_DIRECTORY_SOURCE_NO_CADDY_DB_CHANGE"
      and plan["base_image_id"]==expected_image and plan["operator_sha256"]==UI_OPERATOR_SHA and plan["source_sha256"]==UI_SOURCES
      and plan["new_drop_sha256"]==UI_DROP_SHA and plan["old_drop_sha256"]==SALES_DROP_SHA and plan["shadow_only"] is False
      and plan["session_continuity"] is True and plan["provider_calls"] is plan["db_role_writes"] is plan["business_writes"] is plan["caddy_restart"] is False)
    v3=read_root_public(SALES_STATE/"state.json",0o600);v=json.loads(v3)
    need(hashlib.sha256(v3).hexdigest()==plan["v3_state_sha256"] and v["plan_pin"]==plan["v3_plan_pin"] and v["plan"]["new_caddy_sha256"]==plan["caddy_config_sha256"])
    apraw=read_root_public(UI_STATE/"applied.json",0o600);ap=json.loads(apraw)
    need(ap==dict(plan_pin=s["plan_pin"],asset_sha256=UI_SOURCES["portal-module-launch-native-sales.js"],session_continuity=True,caddy_restarted=False,db_role_writes=False))
    need(hashlib.sha256(read_root_public(UI_STATE/"employee_sales_ui_overlay.py",0o600,1000000)).hexdigest()==UI_OPERATOR_SHA
      and hashlib.sha256(read_root_public(UI_STATE/"old-drop",0o600,100000)).hexdigest()==SALES_DROP_SHA
      and all(hashlib.sha256(read_root_public(UI_STATE/name,0o600 if name=="employee_sales_button_shadow.py" else 0o444,1000000)).hexdigest()==pin(value) for name,value in UI_SOURCES.items()))
    f=plan["fresh_source"];need(set(f)=={"preview_path","preview_sha256","transfer_receipt_sha256","source_review_sha256","stage_result_sha256","candidate_sha256","scope_sha256","projection_sha256","observed_at","active_count","present_count","unknown_count"})
    need(f["preview_path"]==str(UI_FRESH/"preview.json") and f["active_count"]==14 and f["present_count"]+f["unknown_count"]==28)
    for key in ("preview_sha256","transfer_receipt_sha256","source_review_sha256","stage_result_sha256","candidate_sha256","scope_sha256","projection_sha256"):pin(f[key])
    for name,pin_key in (("source-review.json","source_review_sha256"),("transfer-receipt.json","transfer_receipt_sha256"),("stage-result.json","stage_result_sha256")):
        need(hashlib.sha256(read_root_public(UI_EVIDENCE/name,0o400,1000000)).hexdigest()==f[pin_key])
    need({x.name for x in UI_FRESH.iterdir()}=={"preview.json"} and {x.name for x in UI_RUN.iterdir()}=={"ui.json"})
    # No read of either auth receipt or either financial preview.
    fp=UI_FRESH/"preview.json";st=fp.lstat();need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_gid==EMPLOYEE_UID and stat.S_IMODE(st.st_mode)==0o440 and st.st_nlink==1 and 0<st.st_size<1000000)
    ui_file=UI_RUN/"ui.json";m=ui_file.lstat();need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==EMPLOYEE_UID and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1)
    raw=read_root_public(ui_file,0o440,16000);ui=json.loads(raw)
    need(ui==dict(format="WOKKER_NATIVE_SALES_UI_OVERLAY_V1",base_sales_receipt_sha256=prior["sales_receipt_sha256"],runtime_source_sha256=UI_SOURCES["public_employee_sales_ui_runtime.py"],
       overlay_plan_pin=s["plan_pin"],overlay_approval_pin=s["approval_pin"],asset_sha256=UI_SOURCES["portal-module-launch-native-sales.js"],mount_sha256=UI_SOURCES["employee_sales_ui_mount.py"],
       visual_sha256=UI_SOURCES["sales_visual_preview.py"],fresh_source=f,shadow_only=False,business_writes=False,provider_calls=False))
    return dict(v3=prior,ui_state_sha256=hashlib.sha256(sr).hexdigest(),ui_applied_sha256=hashlib.sha256(apraw).hexdigest(),ui_receipt_sha256=hashlib.sha256(raw).hexdigest(),
      fresh_metadata=[st.st_dev,st.st_ino,st.st_mtime_ns,st.st_size],fresh_source_sha256=f["source_review_sha256"])

def android_employee_socket_proof(mounts,expected_image,expected_id,guest=False,full=False,emergency=False):
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==ANDROID_MOUNTS and len(binds)==24
         and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds}
    need(src["/run/wokker-android-receipt"]==str(ANDROID_RUN)
         and all(src[dst]==str(ANDROID_STATE/name) for dst,name in ANDROID_ADD.items()))
    normalized=[x for x in mounts if x["destination"] not in (*ANDROID_ADD,"/run/wokker-android-receipt")]
    prior=ui_employee_socket_proof(normalized,expected_image,expected_id,android=True,guest=guest,full=full,emergency=emergency)
    d=ANDROID_STATE.lstat();need(ANDROID_STATE.resolve()==ANDROID_STATE and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and stat.S_IMODE(d.st_mode)==0o700)
    d=ANDROID_RUN.lstat();need(ANDROID_RUN.resolve()==ANDROID_RUN and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o750 and {x.name for x in ANDROID_RUN.iterdir()}=={"android.json"})
    sr=read_root_public(ANDROID_STATE/"state.json",0o600);s=json.loads(sr);plan=s["plan"]
    need(set(s)=={"format","plan","plan_pin","approval_pin"} and s["format"]=="WOKKER_EXISTING_ANDROID_OVERLAY_STATE_V1"
      and s["plan_pin"]==sha(plan) and pin(s["approval_pin"]) and plan["format"]=="WOKKER_EXISTING_ANDROID_OVERLAY_REVIEW_V1"
      and plan["operator_sha256"]==ANDROID_OPERATOR_SHA and plan["sources"]==ANDROID_SOURCES and plan["base_image_id"]==expected_image
      and plan["old_drop_sha256"]==UI_DROP_SHA and plan["new_drop_sha256"]==ANDROID_DROP_SHA
      and plan["old_caddy_sha256"]==SALES_SOURCES["Caddyfile.employee-sales-pilot"] and plan["new_caddy_sha256"]==ANDROID_CADDY_SHA
      and plan["shadow_only"] is False and plan["session_continuity"] is True
      and plan["apk_changed"] is plan["provider_calls"] is plan["db_role_writes"] is plan["business_writes"] is plan["push_enabled"] is plan["ota_enabled"] is False)
    ui=read_root_public(UI_STATE/"state.json",0o600);u=json.loads(ui)
    need(hashlib.sha256(ui).hexdigest()==plan["base_ui_state_sha256"] and u["plan_pin"]==plan["base_ui_plan_pin"] and u["plan"]["fresh_source"]==plan["base_source"])
    apraw=read_root_public(ANDROID_STATE/"applied.json",0o600);ap=json.loads(apraw)
    need(ap==dict(plan_pin=s["plan_pin"],session_continuity=True,apk_changed=False,provider_calls=False,db_role_writes=False,caddy_changed=True))
    shadow=read_root_public(ANDROID_STATE/"shadow-result.json",0o600)
    need(json.loads(shadow)==dict(plan_pin=s["plan_pin"],public_unchanged=True,provider_calls=False,db_writes=False))
    need(hashlib.sha256(read_root_public(ANDROID_STATE/"employee_android_overlay.py",0o600,1000000)).hexdigest()==ANDROID_OPERATOR_SHA
      and hashlib.sha256(read_root_public(ANDROID_STATE/"old-drop",0o600,100000)).hexdigest()==UI_DROP_SHA
      and hashlib.sha256(read_root_public(ANDROID_STATE/"old-Caddyfile",0o600,100000)).hexdigest()==plan["old_caddy_sha256"]
      and all(hashlib.sha256(read_root_public(ANDROID_STATE/name,0o444,1000000)).hexdigest()==pin(value) for name,value in ANDROID_SOURCES.items()))
    cp=FULL_STATE/"old-Caddyfile" if full else ANDROID_CADDY;cs=cp.lstat();need(cp.resolve()==cp and stat.S_ISREG(cs.st_mode) and cs.st_uid==0 and cs.st_nlink==1 and stat.S_IMODE(cs.st_mode) in (0o600,0o644))
    need(hashlib.sha256(read_root_public(cp,stat.S_IMODE(cs.st_mode),100000)).hexdigest()==ANDROID_CADDY_SHA)
    f=ANDROID_RUN/"android.json";m=f.lstat();need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==EMPLOYEE_UID and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1)
    raw=read_root_public(f,0o440,16000);receipt=json.loads(raw)
    need(set(receipt)==set("format base_ui_receipt_sha256 runtime_sha256 android_mount_sha256 guard_sha256 caddy_config_sha256 approval_sha256 created_at shadow_only apk_changed ota_enabled push_enabled module_writes provider_calls".split())
      and receipt["format"]=="WOKKER_EXISTING_ANDROID_NATIVE_OVERLAY_V1" and receipt["base_ui_receipt_sha256"]==prior["ui_receipt_sha256"] and receipt["approval_sha256"]==s["approval_pin"]
      and receipt["runtime_sha256"]==ANDROID_SOURCES["public_employee_android_runtime.py"] and receipt["android_mount_sha256"]==ANDROID_SOURCES["android_existing_native_mount.py"]
      and receipt["guard_sha256"]==ANDROID_SOURCES["public_employee_android_guard.py"] and receipt["caddy_config_sha256"]==ANDROID_CADDY_SHA
      and receipt["shadow_only"] is receipt["apk_changed"] is receipt["ota_enabled"] is receipt["push_enabled"] is receipt["module_writes"] is receipt["provider_calls"] is False
      and utc(receipt["created_at"])<=datetime.now(timezone.utc))
    return dict(ui=prior,android_state_sha256=hashlib.sha256(sr).hexdigest(),android_applied_sha256=hashlib.sha256(apraw).hexdigest(),
      android_shadow_sha256=hashlib.sha256(shadow).hexdigest(),android_receipt_sha256=hashlib.sha256(raw).hexdigest(),caddy_sha256=ANDROID_CADDY_SHA)
def guest_employee_socket_proof(mounts,expected_image,expected_id,full=False,emergency=False):
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==GUEST_MOUNTS and len(binds)==26
      and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds}
    need(src["/run/wokker-guest-assets-receipt"]==str(GUEST_RUN) and src["/run/public_employee_guest_held_runtime.py"]==str(GUEST_STATE/"public_employee_guest_held_runtime.py")
      and all(src[dst]==str(GUEST_STATE/name) for dst,(name,_) in GUEST_REPLACE.items()))
    normalized=[]
    for x in mounts:
        dst=x["destination"]
        if dst in ("/run/wokker-guest-assets-receipt","/run/public_employee_guest_held_runtime.py"):continue
        if dst in GUEST_REPLACE:
            name,path=GUEST_REPLACE[dst];x=dict(x,source=str(path/name))
        normalized.append(x)
    prior=android_employee_socket_proof(normalized,expected_image,expected_id,guest=True,full=full,emergency=emergency)
    d=GUEST_STATE.lstat();need(GUEST_STATE.resolve()==GUEST_STATE and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and stat.S_IMODE(d.st_mode)==0o700)
    d=GUEST_RUN.lstat();need(GUEST_RUN.resolve()==GUEST_RUN and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o750 and {x.name for x in GUEST_RUN.iterdir()}=={"guest.json"})
    sr=read_root_public(GUEST_STATE/"state.json",0o600);s=json.loads(sr);plan=s["plan"]
    need(set(s)=={"format","plan","plan_pin","approval_pin"} and s["format"]=="WOKKER_GUEST_HELD_WEB_ASSETS_STATE_V1" and s["plan_pin"]==sha(plan) and pin(s["approval_pin"])
      and plan["format"]=="WOKKER_GUEST_HELD_WEB_ASSETS_REVIEW_V1" and plan["operator_sha256"]==GUEST_OPERATOR_SHA and plan["source_sha256"]==GUEST_SOURCES
      and plan["base_image_id"]==expected_image and plan["base_android_state_sha256"]==prior["android_state_sha256"]
      and plan["old_drop_sha256"]==ANDROID_DROP_SHA and plan["new_drop_sha256"]==GUEST_DROP_SHA and plan["caddy_sha256"]==ANDROID_CADDY_SHA
      and plan["session_continuity"] is True and plan["provider_calls"] is plan["business_writes"] is plan["db_role_writes"] is plan["caddy_restart"] is plan["apk_changed"] is False
      and pin(plan["base_android_receipt_sha256"]) and pin(plan["base_container_id"]))
    old=json.loads(read_root_public(ANDROID_STATE/"state.json",0o600));need(old["plan_pin"]==plan["base_android_plan_pin"])
    apraw=read_root_public(GUEST_STATE/"applied.json",0o600);shadow=read_root_public(GUEST_STATE/"shadow-result.json",0o600)
    need(json.loads(apraw)==dict(plan_pin=s["plan_pin"],session_continuity=True,caddy_restart=False,apk_changed=False,provider_calls=False,db_role_writes=False)
      and json.loads(shadow)==dict(plan_pin=s["plan_pin"],public_unchanged=True,provider_calls=False,db_writes=False)
      and hashlib.sha256(read_root_public(GUEST_STATE/"employee_guest_held_overlay.py",0o600,1000000)).hexdigest()==GUEST_OPERATOR_SHA
      and hashlib.sha256(read_root_public(GUEST_STATE/"old-drop",0o600,100000)).hexdigest()==ANDROID_DROP_SHA
      and all(hashlib.sha256(read_root_public(GUEST_STATE/name,0o444,1000000)).hexdigest()==pin(value) for name,value in GUEST_SOURCES.items()))
    f=GUEST_RUN/"guest.json";m=f.lstat();need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==EMPLOYEE_UID and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1)
    raw=read_root_public(f,0o440,16000);receipt=json.loads(raw)
    need(set(receipt)==set("format base_android_receipt_sha256 runtime_sha256 assets native_trace_sha256 approval_sha256 created_at shadow_only business_writes provider_calls apk_changed".split())
      and receipt["format"]=="WOKKER_GUEST_HELD_WEB_ASSETS_OVERLAY_V1" and receipt["base_android_receipt_sha256"]==prior["android_receipt_sha256"]
      and receipt["approval_sha256"]==s["approval_pin"] and receipt["runtime_sha256"]==GUEST_SOURCES["public_employee_guest_held_runtime.py"]
      and receipt["assets"]=={"frontend/"+n:GUEST_SOURCES[n] for n in ("portal-pilot.js","portal-mobile.js")} and receipt["native_trace_sha256"]==GUEST_SOURCES["android_existing_native_mount.py"]
      and receipt["shadow_only"] is receipt["business_writes"] is receipt["provider_calls"] is receipt["apk_changed"] is False and utc(receipt["created_at"])<=datetime.now(timezone.utc))
    return dict(android=prior,guest_state_sha256=hashlib.sha256(sr).hexdigest(),guest_applied_sha256=hashlib.sha256(apraw).hexdigest(),guest_shadow_sha256=hashlib.sha256(shadow).hexdigest(),guest_receipt_sha256=hashlib.sha256(raw).hexdigest(),caddy_sha256=ANDROID_CADDY_SHA)
def gitblob(raw):return hashlib.sha1(("blob "+str(len(raw))).encode()+bytes([0])+raw).hexdigest()
def root_dir(p,gid,mode):
    d=p.lstat();need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==gid and stat.S_IMODE(d.st_mode)==mode)
    return d
def public_group_source(p,gid,blob):
    m=p.lstat();need(m.st_gid==gid and gitblob(read_root_public(p,0o440,1000000))==blob)
def secret_metadata(p,gid):
    m=p.lstat();need(p.resolve()==p and stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==gid and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1 and 0<m.st_size<16000)
    return [m.st_dev,m.st_ino,m.st_mtime_ns,m.st_size]
def full_state_proof(expected_image):
    root_dir(FULL_STATE,0,0o700);root_dir(FULL_COMBINED,0,0o700);root_dir(FULL_WORKER_STATE,0,0o700)
    sr=read_root_public(FULL_STATE/"state.json",0o600);s=json.loads(sr);plan=s["plan"]
    need(set(s)=={"format","plan","plan_pin","approval_pin"} and s["format"]=="WOKKER_FULL_SALES_WEB_SIDECAR_STATE_V2" and s["plan_pin"]==sha(plan) and pin(s["approval_pin"])
      and plan["format"]=="WOKKER_FULL_SALES_WEB_SIDECAR_REVIEW_V2" and plan["source_head"]=="68a0965e9bd0a08a9ab7171de8673cc47096d596" and plan["operator_sha256"]==FULL_OPERATOR_SHA and plan["entry_guard_sha256"]==FULL_ENTRY_SHA
      and plan["source_blobs"]==FULL_PINS and plan["shadow_source_blobs"]==FULL_SHADOW_PINS and plan["helper_blobs"]==FULL_HELPER_PINS
      and plan["old_drop_sha256"]==EMERGENCY_DROP_SHA and plan["new_drop_sha256"]==FULL_DROP_SHA and plan["old_caddy_sha256"]==ANDROID_CADDY_SHA and plan["new_caddy_sha256"]==FULL_CADDY_SHA
      and plan["provider_calls"] is plan["business_writes"] is plan["session_revoke"] is plan["apk_changed"] is False and plan["primary_restart"] is plan["future_primary_composed_restart"] is plan["caddy_restart"] is True and plan["cutover_mode"]=="CONTROLLED_CADDY_RESTART_PARTOF_PRIMARY_2_6_2")
    need(hashlib.sha256(read_root_public(FULL_STATE/"full_sales_web_sidecar_operator.py",0o600,1000000)).hexdigest()==FULL_OPERATOR_SHA
      and hashlib.sha256(read_root_public(FULL_STATE/"full_sales_entry_restart_guard.py",0o444,1000000)).hexdigest()==FULL_ENTRY_SHA
      and hashlib.sha256(read_root_public(FULL_STATE/"old-drop",0o600,100000)).hexdigest()==EMERGENCY_DROP_SHA
      and hashlib.sha256(read_root_public(FULL_STATE/"old-Caddyfile",0o600,100000)).hexdigest()==ANDROID_CADDY_SHA
      and hashlib.sha256(read_root_public(SALES_DROP,0o644,100000)).hexdigest()==PANEL_DROP_SHA
      and hashlib.sha256(read_root_public(ANDROID_CADDY,0o644,100000)).hexdigest()==PANEL_CADDY_SHA
      and hashlib.sha256(read_root_public(FULL_SIDE_UNIT,0o644,100000)).hexdigest()==pin(plan["sidecar_unit_sha256"])
      and hashlib.sha256(read_root_public(FULL_READER_UNIT,0o644,100000)).hexdigest()==pin(plan["worker_unit_sha256"]))
    need(all(gitblob(read_root_public(FULL_STATE/name,0o444,1000000))==v for name,v in FULL_PINS.items()))
    need(all(gitblob(read_root_public(FULL_STATE/"shadow-source"/name,0o444,1000000))==v for name,v in FULL_SHADOW_PINS.items()))
    need(all(gitblob(read_root_public(FULL_STATE/"helper"/name,0o600,1000000))==v for name,v in FULL_HELPER_PINS.items()))
    cr=read_root_public(FULL_COMBINED/"combined-state.json",0o600);cq=json.loads(cr)
    need(cq["format"]=="WOKKER_COMBINED_READER_RESTART_GUEST_WEB_V1" and cq["sales_plan_pin"]==plan["combined_sales_plan_pin"] and pin(cq["sales_approval_pin"])
      and cq["old_drop_sha256"]==GUEST_DROP_SHA and cq["new_drop_sha256"]==FULL_COMBINED_DROP_SHA
      and cq["public_routes_changed"] is cq["business_writes"] is cq["provider_calls"] is False
      and hashlib.sha256(read_root_public(FULL_COMBINED/"control_sales_combined_restart_guard.py",0o444,1000000)).hexdigest()==FULL_COMBINED_SHA)
    ar=read_root_public(FULL_STATE/"applied.json",0o400);ap=json.loads(ar)
    need(ap==dict(format="WOKKER_FULL_SALES_WEB_SIDECAR_APPLIED_V2",plan_pin=s["plan_pin"],prior_primary_container_id=plan["base_container_id"],primary_container_id=ap["primary_container_id"],sidecar_container_id=ap["sidecar_container_id"],primary_restart=True,session_revoke=False,provider_calls=False,business_writes=False,caddy_changed=True)
      and pin(ap["prior_primary_container_id"]) and pin(ap["primary_container_id"]) and pin(ap["sidecar_container_id"]) and len({ap["prior_primary_container_id"],ap["primary_container_id"],ap["sidecar_container_id"]})==3)
    # Bind the actual recovered predecessor proof without reading session
    # credentials or pretending the old drop/Caddy is still active.
    root_dir(EMERGENCY_STATE,0,0o700)
    es=read_root_public(EMERGENCY_STATE/"state.json",0o600);ea=read_root_public(EMERGENCY_STATE/"applied.json",0o400);eq=json.loads(es);ep=eq["plan"]
    need(hashlib.sha256(es).hexdigest()==plan["emergency_state_sha256"] and hashlib.sha256(ea).hexdigest()==plan["emergency_applied_sha256"]
      and eq["format"]=="WOKKER_EMERGENCY_PRIMARY_COMPOSED_STATE_V1" and eq["plan_pin"]==sha(ep) and pin(eq["approval_pin"])
      and ep["guard_sha256"]==EMERGENCY_GUARD_SHA and ep["operator_sha256"]==EMERGENCY_OPERATOR_SHA and ep["source_blobs"]==EMERGENCY_PINS
      and ep["new_drop_sha256"]==EMERGENCY_DROP_SHA and ep["combined_state_sha256"]==hashlib.sha256(cr).hexdigest()
      and ep["worker_applied_sha256"]==plan["worker_applied_sha256"] and ep["worker_container_id"]==plan["worker_container_id"] and ep["caddy_sha256"]==ANDROID_CADDY_SHA
      and json.loads(ea)==dict(format="WOKKER_EMERGENCY_PRIMARY_COMPOSED_APPLIED_V1",plan_pin=eq["plan_pin"],primary_restarted=True,caddy_changed=False,session_revoke=False,worker_preserved=True))
    need(all(gitblob(read_root_public(EMERGENCY_STATE/name,0o444,1000000))==v for name,v in EMERGENCY_PINS.items()))
    pg=Path("/mnt/wokker-db-secure/socket");d=pg.lstat();sock=pg/".s.PGSQL.55432";st=sock.lstat();u=0xffffffff
    aclraw=struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,n) for tag,perm,n in ((1,7,u),(2,1,10008),(2,1,EMPLOYEE_UID),(4,0,u),(16,1,u),(32,0,u)))
    need(pg.resolve()==pg and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(st.st_mode)==0o777 and os.getxattr(pg,"system.posix_acl_access",follow_symlinks=False)==aclraw)
    wr=read_root_public(FULL_WORKER_STATE/"applied.json",0o400);wa=json.loads(wr);wpraw=read_root_public(FULL_WORKER_STATE/"start-plan.json",0o400);wp=json.loads(wpraw)
    need(hashlib.sha256(wr).hexdigest()==plan["worker_applied_sha256"] and hashlib.sha256(wpraw).hexdigest()==wa["plan_pin"]
      and wa["format"]=="WOKKER_SALES_FULL_PRIVATE_WORKER_APPLIED_V1" and wa["combined_sales_plan_pin"]==cq["sales_plan_pin"]
      and wa["container_id"]==plan["worker_container_id"] and wa["image_id"]==wp["image_id"]==expected_image
      and wa["private_smoke_no_business_query"] is True and wa["public_ingress"] is wa["provider_calls"] is wa["business_writes"] is False
      and wp["format"]=="WOKKER_SALES_FULL_WORKER_STAGED_OFF_V1" and wp["source_head"]=="0bd629cebc0eeadfa0b6f9b5d3e8e60d74144d7e" and wp["legacy_head"]=="65f2deff806eac5ce31913ce66597437baf08af8" and wp["current_source_mode"]=="IMMUTABLE_POINTER_V1" and wp["historical_boundary_sha256"]==FULL_HIST_SHA
      and wp["worker_started"] is wp["public_ingress"] is wp["provider_calls"] is wp["business_writes"] is False
      and wp["runtime_receipt_sha256"]==wa["runtime_receipt_sha256"] and wp["portal_receipt_sha256"]==wa["portal_receipt_sha256"])
    for p,gid in ((FULL_WORKER_STATE/"code",11008),(FULL_WORKER_STATE/"legacy",11008),(FULL_WORKER_STATE/"reader-proof",11008),(FULL_WORKER_STATE/"portal-code",EMPLOYEE_UID),(FULL_WORKER_STATE/"portal-proof",EMPLOYEE_UID),(FULL_CURRENT,11008)):root_dir(p,gid,0o750)
    for name,v in FULL_CODE_PINS.items():
        public_group_source(FULL_WORKER_STATE/"code"/name,11008,v)
        if name!="private_reader_runtime.py":public_group_source(FULL_WORKER_STATE/"portal-code"/name,EMPLOYEE_UID,v)
    for name,v in FULL_LEGACY_PINS.items():public_group_source(FULL_WORKER_STATE/"legacy"/name,11008,v)
    # Never open peer.key or normalized business source files. Explicit
    # read-only reader pointer is permitted to change after its own approved CAS.
    secret=[secret_metadata(FULL_WORKER_STATE/"reader-proof"/"peer.key",11008),secret_metadata(FULL_WORKER_STATE/"portal-proof"/"peer.key",EMPLOYEE_UID)]
    need(hashlib.sha256(read_root_public(FULL_WORKER_STATE/"reader-proof"/"runtime.json",0o440,16000)).hexdigest()==wp["runtime_receipt_sha256"]
      and hashlib.sha256(read_root_public(FULL_WORKER_STATE/"portal-proof"/"peer.json",0o440,16000)).hexdigest()==wp["portal_receipt_sha256"])
    out=dict(state_sha256=hashlib.sha256(sr).hexdigest(),applied_sha256=hashlib.sha256(ar).hexdigest(),combined_sha256=hashlib.sha256(cr).hexdigest(),worker_applied_sha256=hashlib.sha256(wr).hexdigest(),worker_plan_sha256=hashlib.sha256(wpraw).hexdigest(),base_id=ap["primary_container_id"],side_id=ap["sidecar_container_id"],reader_id=wa["container_id"],reader_socket_device=wa["socket_device"],reader_socket_inode=wa["socket_inode"],pg_identity=[d.st_dev,d.st_ino,d.st_uid,d.st_gid,st.st_dev,st.st_ino,st.st_uid,st.st_gid],pg_acl_sha256=hashlib.sha256(aclraw).hexdigest(),secret_metadata=secret)
    return panel_proof(hotfix_proof(out,wp),expected_image)
def hotfix_proof(out,wp):
    """Either exact unchanged #1166 or exact separately applied #1168.
    Actual cohort is frozen at admission; no live profile transition allowed.
    """
    if not (HOTFIX_STATE/"applied.json").exists():
        need(not HOTFIX_DROP.exists() and not STATIC_DROP.exists() and not (STATIC_STATE/"applied.json").exists());return out
    root_dir(HOTFIX_STATE,0,0o700);root_dir(HOTFIX_STATE/"portal-code",EMPLOYEE_UID,0o750)
    sr=read_root_public(HOTFIX_STATE/"state.json",0o600);s=json.loads(sr);p=s["plan"]
    need(set(s)=={"format","plan","plan_pin","approval_pin"} and s["format"]=="WOKKER_SALES_REALDICTROW_PORTAL_HOTFIX_STATE_V1" and s["plan_pin"]==sha(p) and pin(s["approval_pin"])
      and p["format"]=="WOKKER_SALES_REALDICTROW_PORTAL_HOTFIX_REVIEW_V1" and p["scope"]=="TRUSTED_NATIVE_REALDICTROW_NORMALIZATION_ONLY" and p["source_blobs"]==HOTFIX_PINS and p["operator_sha256"]==HOTFIX_OPERATOR_SHA
      and p["prior_sidecar_state_sha256"]==out["state_sha256"] and p["prior_sidecar_applied_sha256"]==out["applied_sha256"] and p["old_sidecar_container_id"]==out["side_id"] and p["primary_container_id"]==out["base_id"] and p["worker_container_id"]==out["reader_id"]
      and p["peer_receipt_sha256"]==wp["portal_receipt_sha256"] and p["worker_runtime_receipt_sha256"]==wp["runtime_receipt_sha256"] and p["caddy_sha256"]==FULL_CADDY_SHA and p["drop_sha256"]==HOTFIX_DROP_SHA
      and p["worker_code_changed"] is p["provider_calls"] is p["business_writes"] is p["session_revoke"] is p["primary_restart"] is p["caddy_restart"] is False and p["sidecar_restart"] is True)
    need(hashlib.sha256(read_root_public(HOTFIX_STATE/"sales_native_realdictrow_hotfix_off.py",0o600,1000000)).hexdigest()==HOTFIX_OPERATOR_SHA
      and hashlib.sha256(read_root_public(HOTFIX_STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py",0o444,1000000)).hexdigest()==HOTFIX_RUNTIME_SHA
      and gitblob(read_root_public(HOTFIX_STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py",0o444,1000000))==HOTFIX_PINS["public_employee_full_sales_sidecar_realdictrow_runtime.py"]
      and hashlib.sha256(read_root_public(HOTFIX_STATE/"portal-code/native_gateway.py",0o440,1000000)).hexdigest()==HOTFIX_GATEWAY_SHA
      and hashlib.sha256(read_root_public(HOTFIX_DROP,0o644,100000)).hexdigest()==HOTFIX_DROP_SHA
      and hashlib.sha256(read_root_public(FULL_SIDE_UNIT,0o644,100000)).hexdigest()==p["old_unit_sha256"])
    for n in ("legacy_reader.py","current_source.py","native_gateway.py"):public_group_source(HOTFIX_STATE/"portal-code"/n,EMPLOYEE_UID,HOTFIX_PINS[n] if n=="native_gateway.py" else FULL_CODE_PINS[n])
    need({x.name for x in (HOTFIX_STATE/"portal-code").iterdir()}=={"native_gateway.py","legacy_reader.py","current_source.py","gateway-hotfix.json"})
    hr=read_root_public(HOTFIX_STATE/"portal-code/gateway-hotfix.json",0o440,16000);q=json.loads(hr)
    need(q==dict(format="WOKKER_SALES_PORTAL_GATEWAY_REALDICTROW_HOTFIX_V1",scope=p["scope"],peer_receipt_sha256=p["peer_receipt_sha256"],worker_runtime_receipt_sha256=p["worker_runtime_receipt_sha256"],old_gateway_blob=FULL_CODE_PINS["native_gateway.py"],new_gateway_blob=HOTFIX_PINS["native_gateway.py"],approval_reference=q["approval_reference"],worker_code_changed=False,provider_calls=False,business_writes=False,session_revoke=False)
      and re.fullmatch("[A-Za-z0-9_.:-]{8,160}",q["approval_reference"]))
    old=p["old_args"];new=p["new_args"];need(type(old)is type(new)is list and len(old)==len(new))
    replacements={str(FULL_STATE/"public_employee_full_sales_sidecar_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro":str(HOTFIX_STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro",str(FULL_WORKER_STATE/"portal-code")+":/run/sales-full-portal-code:ro":str(HOTFIX_STATE/"portal-code")+":/run/sales-full-portal-code:ro"}
    need(all(old.count(k)==1 for k in replacements) and new==[replacements.get(x,x) for x in old])
    ar=read_root_public(HOTFIX_STATE/"applied.json",0o400);a=json.loads(ar)
    need(a==dict(format="WOKKER_SALES_REALDICTROW_PORTAL_HOTFIX_APPLIED_V1",plan_pin=s["plan_pin"],old_sidecar_container_id=out["side_id"],sidecar_container_id=a["sidecar_container_id"],primary_container_id=out["base_id"],worker_container_id=out["reader_id"],primary_restart=False,caddy_restart=False,worker_code_changed=False,session_revoke=False)
      and pin(a["sidecar_container_id"]) and a["sidecar_container_id"] not in (out["side_id"],out["base_id"],out["reader_id"]))
    out2=dict(out,side_id=a["sidecar_container_id"],hotfix=dict(state_sha256=hashlib.sha256(sr).hexdigest(),applied_sha256=hashlib.sha256(ar).hexdigest(),gateway_receipt_sha256=hashlib.sha256(hr).hexdigest()))
    return static_proof(out2,wp,p['new_args'])
def static_proof(out,wp,prior_args):
    if not (STATIC_STATE/"applied.json").exists():
        need(not STATIC_DROP.exists());return out
    root_dir(STATIC_STATE,0,0o700);root_dir(STATIC_STATE/"portal-code",EMPLOYEE_UID,0o750)
    sr=read_root_public(STATIC_STATE/"state.json",0o600);s=json.loads(sr);p=s["plan"];h=out["hotfix"]
    need(set(s)=={"format","plan","plan_pin","approval_pin"} and s["format"]=="WOKKER_SALES_STATIC_ASSETS_PORTAL_HOTFIX_STATE_V1" and s["plan_pin"]==sha(p) and pin(s["approval_pin"])
      and p["format"]=="WOKKER_SALES_STATIC_ASSETS_HOTFIX_REVIEW_V1" and p["scope"]=="TRUSTED_NATIVE_REALDICTROW_AND_IMMUTABLE_PUBLIC_ASSETS_ONLY" and p["source_blobs"]==STATIC_PINS and p["operator_sha256"]==STATIC_OPERATOR_SHA
      and p["prior_sidecar_state_sha256"]==h["state_sha256"] and p["prior_sidecar_applied_sha256"]==h["applied_sha256"] and p["old_sidecar_container_id"]==out["side_id"] and p["primary_container_id"]==out["base_id"] and p["worker_container_id"]==out["reader_id"]
      and p["peer_receipt_sha256"]==wp["portal_receipt_sha256"] and p["worker_runtime_receipt_sha256"]==wp["runtime_receipt_sha256"] and p["caddy_sha256"]==FULL_CADDY_SHA and p["drop_sha256"]==STATIC_DROP_SHA
      and p["worker_code_changed"] is p["provider_calls"] is p["business_writes"] is p["session_revoke"] is p["primary_restart"] is p["caddy_restart"] is False and p["sidecar_restart"] is True)
    need(hashlib.sha256(read_root_public(STATIC_STATE/"sales_static_assets_hotfix_off.py",0o600,1000000)).hexdigest()==STATIC_OPERATOR_SHA
      and hashlib.sha256(read_root_public(STATIC_STATE/"public_employee_full_sales_sidecar_static_assets_runtime.py",0o444,1000000)).hexdigest()==STATIC_RUNTIME_SHA
      and gitblob(read_root_public(STATIC_STATE/"public_employee_full_sales_sidecar_static_assets_runtime.py",0o444,1000000))==STATIC_PINS["public_employee_full_sales_sidecar_static_assets_runtime.py"]
      and hashlib.sha256(read_root_public(STATIC_STATE/"portal-code/native_gateway.py",0o440,1000000)).hexdigest()==STATIC_GATEWAY_SHA
      and hashlib.sha256(read_root_public(STATIC_DROP,0o644,100000)).hexdigest()==STATIC_DROP_SHA
      and hashlib.sha256(read_root_public(FULL_SIDE_UNIT,0o644,100000)).hexdigest()==p["old_unit_sha256"])
    for n in ("legacy_reader.py","current_source.py","native_gateway.py"):public_group_source(STATIC_STATE/"portal-code"/n,EMPLOYEE_UID,STATIC_PINS["native_gateway_public_assets.py"] if n=="native_gateway.py" else FULL_CODE_PINS[n])
    need({x.name for x in (STATIC_STATE/"portal-code").iterdir()}=={"native_gateway.py","legacy_reader.py","current_source.py","gateway-hotfix.json"})
    hr=read_root_public(STATIC_STATE/"portal-code/gateway-hotfix.json",0o440,16000);q=json.loads(hr)
    need(q==dict(format="WOKKER_SALES_PORTAL_GATEWAY_REALDICTROW_HOTFIX_V1",scope=p["scope"],peer_receipt_sha256=p["peer_receipt_sha256"],worker_runtime_receipt_sha256=p["worker_runtime_receipt_sha256"],old_gateway_blob=FULL_CODE_PINS["native_gateway.py"],new_gateway_blob=STATIC_PINS["native_gateway_public_assets.py"],approval_reference=q["approval_reference"],worker_code_changed=False,provider_calls=False,business_writes=False,session_revoke=False)
      and re.fullmatch("[A-Za-z0-9_.:-]{8,160}",q["approval_reference"]))
    old=p["old_args"];new=p["new_args"];need(old==prior_args and type(old)is type(new)is list and len(old)==len(new))
    replacements={str(HOTFIX_STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro":str(STATIC_STATE/"public_employee_full_sales_sidecar_static_assets_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro",str(HOTFIX_STATE/"portal-code")+":/run/sales-full-portal-code:ro":str(STATIC_STATE/"portal-code")+":/run/sales-full-portal-code:ro"}
    need(all(old.count(k)==1 for k in replacements) and new==[replacements.get(x,x) for x in old])
    ar=read_root_public(STATIC_STATE/"applied.json",0o400);a=json.loads(ar)
    need(a==dict(format="WOKKER_SALES_STATIC_ASSETS_PORTAL_HOTFIX_APPLIED_V1",plan_pin=s["plan_pin"],old_sidecar_container_id=out["side_id"],sidecar_container_id=a["sidecar_container_id"],primary_container_id=out["base_id"],worker_container_id=out["reader_id"],primary_restart=False,caddy_restart=False,worker_code_changed=False,session_revoke=False)
      and pin(a["sidecar_container_id"]) and a["sidecar_container_id"] not in (out["side_id"],out["base_id"],out["reader_id"]))
    return dict(out,side_id=a["sidecar_container_id"],static=dict(state_sha256=hashlib.sha256(sr).hexdigest(),applied_sha256=hashlib.sha256(ar).hexdigest(),gateway_receipt_sha256=hashlib.sha256(hr).hexdigest()))
def panel_proof(out,expected_image):
    """Exact applied management successor; old primary/sidecar remain historical."""
    root_dir(PANEL_STATE,0,0o700);root_dir(PANEL_STATE/"profile-source",0,0o700)
    root_dir(PANEL_STATE/"owner-source",EMPLOYEE_UID,0o750)
    root_dir(Path(PANEL_STATUS),EMPLOYEE_UID,0o750)
    sr=read_root_public(PANEL_STATE/"state.json",0o600);s=json.loads(sr);p=s["plan"]
    need(set(s)=={"format","plan","plan_pin","approval_pin"} and s["format"]=="WOKKER_OWNER_MANAGEMENT_PRIMARY_STATE_V1"
      and s["plan_pin"]==sha(p) and pin(s["approval_pin"]) and "static" in out
      and p["format"]=="WOKKER_OWNER_MANAGEMENT_RELEASE_REVIEW_V1" and p["source_blobs"]==PANEL_SOURCE_BLOBS
      and p["primary_container_id"]==out["base_id"] and p["sidecar_container_id"]==out["side_id"] and p["worker_id"]==out["reader_id"]
      and p["old_mount_count"]==27 and p["new_mount_count"]==30 and p["primary_image_id"]==expected_image
      and p["old_guard_sha256"]==FULL_ENTRY_SHA and p["guard_sha256"]==PANEL_GUARD_SHA and p["sales_supervisor_sha256"]==PANEL_SUP_SHA
      and p["operator_sha256"]==PANEL_RELEASE_SHA and p["runtime_sha256"]==PANEL_RUNTIME_SHA
      and p["old_drop_sha256"]==FULL_DROP_SHA and p["new_drop_sha256"]==PANEL_DROP_SHA and p["old_caddy_sha256"]==FULL_CADDY_SHA and p["new_caddy_sha256"]==PANEL_CADDY_SHA
      and p["side_drop_sha256"]==PANEL_SIDE_DROP_SHA and p["worker_drop_sha256"]==PANEL_WORK_DROP_SHA and p["export_unit_sha256"]==PANEL_EXPORT_SHA and p["timer_sha256"]==PANEL_TIMER_SHA
      and all(pin(p[k]) for k in ("old_primary_profile_sha256","new_primary_profile_sha256","owner_proof_sha256","core_drain_proof_sha256","owner_receipt_sha256"))
      and p["activation_allowed"] is p["needs_successor_guards"] is p["provider_calls"] is p["business_writes"] is p["session_revoke"] is p["worker_restart"] is False
      and p["primary_restart"] is p["caddy_restart"] is True)
    need(json.loads(read_root_public(PANEL_STATE/"sources.json",0o600))==PANEL_SOURCE_BLOBS
      and {x.name for x in (PANEL_STATE/"profile-source").iterdir()}==set(PANEL_SOURCE_BLOBS)
      and all(gitblob(read_root_public(PANEL_STATE/"profile-source"/n,0o444,1000000))==v for n,v in PANEL_SOURCE_BLOBS.items())
      and all(gitblob(read_root_public(PANEL_STATE/n,0o444,1000000))==v for n,v in PANEL_OPS_BLOBS.items()))
    owners={"owner_management_status_donor.py","admin_management_status.py","admin_management_metrics_schema.py","management.html","management.css","management.js"}
    need({x.name for x in (PANEL_STATE/"owner-source").iterdir()}==owners|{"owner.json"})
    for n in owners:public_group_source(PANEL_STATE/"owner-source"/n,EMPLOYEE_UID,PANEL_SOURCE_BLOBS[n])
    owner=PANEL_STATE/"owner-source/owner.json";m=owner.lstat();need(m.st_gid==EMPLOYEE_UID)
    ownerraw=read_root_public(owner,0o440,16000);q=json.loads(ownerraw)
    need(hashlib.sha256(ownerraw).hexdigest()==p["owner_receipt_sha256"] and q["format"]=="WOKKER_OWNER_MANAGEMENT_PRIMARY_V1"
      and type(q["owner_user_id"]) is int and q["owner_user_id"]>0 and q["source_blobs"]=={n:PANEL_SOURCE_BLOBS[n] for n in owners} and pin(q["approval_sha256"]) and q["write_api"] is False)
    for path,v in ((PANEL_SIDE_DROP,PANEL_SIDE_DROP_SHA),(PANEL_WORK_DROP,PANEL_WORK_DROP_SHA),(PANEL_EXPORT_UNIT,PANEL_EXPORT_SHA),(PANEL_TIMER,PANEL_TIMER_SHA)):
        need(hashlib.sha256(read_root_public(path,0o644,100000)).hexdigest()==v)
    ar=read_root_public(PANEL_STATE/"applied.json",0o600);a=json.loads(ar)
    need(a==dict(format="WOKKER_OWNER_MANAGEMENT_PRIMARY_APPLIED_V1",plan_pin=s["plan_pin"],sidecar_id=a["sidecar_id"],worker_id=out["reader_id"],session_revoke=False,provider_calls=False,business_writes=False)
      and pin(a["sidecar_id"]) and a["sidecar_id"] not in (out["side_id"],out["base_id"],out["reader_id"]))
    # The successor writes native ready.json after its primary restart. Bind
    # actual current primary and exact socket again in prior guest proof.
    ready=json.loads(read_root_public(SALES_RUN/"ready.json",0o600));primary=ident(ready["container_id"])
    need(primary not in (out["base_id"],out["side_id"],out["reader_id"],a["sidecar_id"]))
    return dict(out,base_id=primary,side_id=a["sidecar_id"],panel=dict(state_sha256=hashlib.sha256(sr).hexdigest(),applied_sha256=hashlib.sha256(ar).hexdigest()))
def emergency_state_proof(expected_image):
    """Only #1164 actual emergency primary and exact private V2 reader.
    Never read either HMAC secret, financial pointer or financial data.
    """
    root_dir(EMERGENCY_STATE,0,0o700);root_dir(FULL_COMBINED,0,0o700);root_dir(FULL_WORKER_STATE,0,0o700)
    need(not (FULL_STATE/"applied.json").exists())
    sr=read_root_public(EMERGENCY_STATE/"state.json",0o600);s=json.loads(sr);plan=s["plan"]
    need(set(s)=={"format","plan","plan_pin","approval_pin"} and s["format"]=="WOKKER_EMERGENCY_PRIMARY_COMPOSED_STATE_V1" and s["plan_pin"]==sha(plan) and pin(s["approval_pin"])
      and set(plan)==set("format guard_sha256 runtime_blob source_blobs operator_sha256 combined_state_sha256 old_drop_sha256 new_drop_sha256 caddy_sha256 worker_applied_sha256 worker_container_id primary_absent provider_calls business_writes session_revoke caddy_changed".split())
      and plan["format"]=="WOKKER_EMERGENCY_PRIMARY_COMPOSED_REVIEW_V1" and plan["guard_sha256"]==EMERGENCY_GUARD_SHA and plan["operator_sha256"]==EMERGENCY_OPERATOR_SHA
      and plan["source_blobs"]==EMERGENCY_PINS and plan["runtime_blob"]==EMERGENCY_PINS["public_employee_guest_composed_runtime.py"]
      and plan["old_drop_sha256"]==FULL_COMBINED_DROP_SHA and plan["new_drop_sha256"]==EMERGENCY_DROP_SHA and plan["caddy_sha256"]==ANDROID_CADDY_SHA
      and plan["primary_absent"] is True and plan["provider_calls"] is plan["business_writes"] is plan["session_revoke"] is plan["caddy_changed"] is False)
    need(hashlib.sha256(read_root_public(EMERGENCY_STATE/"emergency_primary_recovery_off.py",0o600,1000000)).hexdigest()==EMERGENCY_OPERATOR_SHA
      and hashlib.sha256(read_root_public(EMERGENCY_STATE/"emergency_primary_restart_guard.py",0o444,1000000)).hexdigest()==EMERGENCY_GUARD_SHA
      and hashlib.sha256(read_root_public(EMERGENCY_STATE/"public_employee_guest_composed_runtime.py",0o444,1000000)).hexdigest()==EMERGENCY_RUNTIME_SHA
      and all(gitblob(read_root_public(EMERGENCY_STATE/name,0o444,1000000))==v for name,v in EMERGENCY_PINS.items())
      and hashlib.sha256(read_root_public(EMERGENCY_STATE/"old-drop",0o600,100000)).hexdigest()==FULL_COMBINED_DROP_SHA
      and hashlib.sha256(read_root_public(SALES_DROP,0o644,100000)).hexdigest()==EMERGENCY_DROP_SHA
      and hashlib.sha256(read_root_public(ANDROID_CADDY,0o644,100000)).hexdigest()==ANDROID_CADDY_SHA)
    cr=read_root_public(FULL_COMBINED/"combined-state.json",0o600);cq=json.loads(cr)
    need(hashlib.sha256(cr).hexdigest()==plan["combined_state_sha256"] and cq["format"]=="WOKKER_COMBINED_READER_RESTART_GUEST_WEB_V1" and pin(cq["sales_plan_pin"]) and pin(cq["sales_approval_pin"])
      and cq["old_drop_sha256"]==GUEST_DROP_SHA and cq["new_drop_sha256"]==FULL_COMBINED_DROP_SHA and cq["public_routes_changed"] is cq["business_writes"] is cq["provider_calls"] is False
      and hashlib.sha256(read_root_public(FULL_COMBINED/"control_sales_combined_restart_guard.py",0o444,1000000)).hexdigest()==FULL_COMBINED_SHA)
    ar=read_root_public(EMERGENCY_STATE/"applied.json",0o400);ap=json.loads(ar)
    need(ap==dict(format="WOKKER_EMERGENCY_PRIMARY_COMPOSED_APPLIED_V1",plan_pin=s["plan_pin"],primary_restarted=True,caddy_changed=False,session_revoke=False,worker_preserved=True))
    # Exact executable-only ACL for the independently approved two native
    # consumers; neither portal nor reader acquires another host capability.
    pg=Path("/mnt/wokker-db-secure/socket");d=pg.lstat();sock=pg/".s.PGSQL.55432";st=sock.lstat();u=0xffffffff
    aclraw=struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,n) for tag,perm,n in ((1,7,u),(2,1,10008),(2,1,EMPLOYEE_UID),(4,0,u),(16,1,u),(32,0,u)))
    need(pg.resolve()==pg and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(st.st_mode)==0o777 and os.getxattr(pg,"system.posix_acl_access",follow_symlinks=False)==aclraw)
    wr=read_root_public(FULL_WORKER_STATE/"applied.json",0o400);wa=json.loads(wr);wpraw=read_root_public(FULL_WORKER_STATE/"start-plan.json",0o400);wp=json.loads(wpraw)
    need(hashlib.sha256(wr).hexdigest()==plan["worker_applied_sha256"] and hashlib.sha256(wpraw).hexdigest()==wa["plan_pin"]
      and wa["format"]=="WOKKER_SALES_FULL_PRIVATE_WORKER_APPLIED_V1" and wa["combined_sales_plan_pin"]==cq["sales_plan_pin"]
      and wa["container_id"]==plan["worker_container_id"] and wa["image_id"]==wp["image_id"]==expected_image
      and wa["private_smoke_no_business_query"] is True and wa["public_ingress"] is wa["provider_calls"] is wa["business_writes"] is False
      and wp["format"]=="WOKKER_SALES_FULL_WORKER_STAGED_OFF_V1" and wp["source_head"]=="0bd629cebc0eeadfa0b6f9b5d3e8e60d74144d7e" and wp["legacy_head"]=="65f2deff806eac5ce31913ce66597437baf08af8" and wp["current_source_mode"]=="IMMUTABLE_POINTER_V1" and wp["historical_boundary_sha256"]==FULL_HIST_SHA
      and wp["worker_started"] is wp["public_ingress"] is wp["provider_calls"] is wp["business_writes"] is False
      and wp["runtime_receipt_sha256"]==wa["runtime_receipt_sha256"] and wp["portal_receipt_sha256"]==wa["portal_receipt_sha256"])
    for p,gid in ((FULL_WORKER_STATE/"code",11008),(FULL_WORKER_STATE/"legacy",11008),(FULL_WORKER_STATE/"reader-proof",11008),(FULL_WORKER_STATE/"portal-code",EMPLOYEE_UID),(FULL_WORKER_STATE/"portal-proof",EMPLOYEE_UID),(FULL_CURRENT,11008)):root_dir(p,gid,0o750)
    for name,v in FULL_CODE_PINS.items():
        public_group_source(FULL_WORKER_STATE/"code"/name,11008,v)
        if name!="private_reader_runtime.py":public_group_source(FULL_WORKER_STATE/"portal-code"/name,EMPLOYEE_UID,v)
    for name,v in FULL_LEGACY_PINS.items():public_group_source(FULL_WORKER_STATE/"legacy"/name,11008,v)
    # Never open peer.key or normalized business source files. Explicit
    # read-only reader pointer is permitted to change after its own approved CAS.
    secret=[secret_metadata(FULL_WORKER_STATE/"reader-proof"/"peer.key",11008),secret_metadata(FULL_WORKER_STATE/"portal-proof"/"peer.key",EMPLOYEE_UID)]
    need(hashlib.sha256(read_root_public(FULL_WORKER_STATE/"reader-proof"/"runtime.json",0o440,16000)).hexdigest()==wp["runtime_receipt_sha256"]
      and hashlib.sha256(read_root_public(FULL_WORKER_STATE/"portal-proof"/"peer.json",0o440,16000)).hexdigest()==wp["portal_receipt_sha256"])
    return dict(state_sha256=hashlib.sha256(sr).hexdigest(),applied_sha256=hashlib.sha256(ar).hexdigest(),combined_sha256=hashlib.sha256(cr).hexdigest(),worker_applied_sha256=hashlib.sha256(wr).hexdigest(),worker_plan_sha256=hashlib.sha256(wpraw).hexdigest(),reader_id=wa["container_id"],reader_socket_device=wa["socket_device"],reader_socket_inode=wa["socket_inode"],pg_identity=[d.st_dev,d.st_ino,d.st_uid,d.st_gid,st.st_dev,st.st_ino,st.st_uid,st.st_gid],pg_acl_sha256=hashlib.sha256(aclraw).hexdigest(),secret_metadata=secret)
def full_primary_proof(mounts,expected_image,expected_id):
    binds=[x for x in mounts if x["type"]=="bind"]
    need(len(binds)==30 and {x["destination"]:x["rw"] for x in binds}==dict(GUEST_MOUNTS,**{EMERGENCY_RUNTIME:False},**{k:False for k in PANEL_MOUNTS}))
    new=[x for x in binds if x["destination"]==EMERGENCY_RUNTIME];need(new==[dict(type="bind",source=str(FULL_STATE/"public_employee_guest_composed_runtime.py"),destination=EMERGENCY_RUNTIME,rw=False)])
    need(all([x for x in binds if x["destination"]==k]==[dict(type="bind",source=v,destination=k,rw=False)] for k,v in PANEL_MOUNTS.items()))
    q=full_state_proof(expected_image);need(q["base_id"]==expected_id)
    prior=guest_employee_socket_proof([x for x in mounts if x["destination"]!=EMERGENCY_RUNTIME and x["destination"] not in PANEL_MOUNTS],expected_image,expected_id,full=True)
    return dict(full=q,primary=prior)
def emergency_primary_proof(mounts,expected_image,expected_id):
    binds=[x for x in mounts if x["type"]=="bind"]
    need(len(binds)==27 and {x["destination"]:x["rw"] for x in binds}==dict(GUEST_MOUNTS,**{EMERGENCY_RUNTIME:False}))
    new=[x for x in binds if x["destination"]==EMERGENCY_RUNTIME];need(new==[dict(type="bind",source=str(EMERGENCY_STATE/"public_employee_guest_composed_runtime.py"),destination=EMERGENCY_RUNTIME,rw=False)])
    q=emergency_state_proof(expected_image)
    prior=guest_employee_socket_proof([x for x in mounts if x["destination"]!=EMERGENCY_RUNTIME],expected_image,expected_id,emergency=True)
    return dict(emergency=q,primary=prior)
def full_side_proof(mounts,expected_image,expected_id):
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==FULL_SIDE_MOUNTS and len(binds)==35 and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds};p=full_state_proof(expected_image);need(p["side_id"]==expected_id)
    hot="hotfix" in p;static="static" in p
    expected={dst:str(FULL_STATE/name) for dst,name in FULL_SIDE_SOURCE.items()}
    if hot:expected["/run/public_employee_full_sales_runtime.py"]=str(HOTFIX_STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py")
    if static:expected["/run/public_employee_full_sales_runtime.py"]=str(STATIC_STATE/"public_employee_full_sales_sidecar_static_assets_runtime.py")
    need(src[str(FULL_SIDE_SOCKET)]==str(FULL_SIDE_SOCKET) and src[str(FULL_READER_SOCKET)]==str(FULL_READER_SOCKET)
      and src["/run/sales-full-portal-code"]==str((STATIC_STATE if static else HOTFIX_STATE if hot else FULL_WORKER_STATE)/"portal-code") and src["/run/sales-full-portal-proof"]==str(FULL_WORKER_STATE/"portal-proof")
      and all(src[dst]==value for dst,value in expected.items()))
    normalized=[]
    for x in mounts:
        dst=x["destination"]
        if dst in FULL_SIDE_EXTRA:continue
        if dst==str(FULL_SIDE_SOCKET):x=dict(x,destination=str(EMPLOYEE_SOCKET_DIR),source=str(EMPLOYEE_SOCKET_DIR))
        normalized.append(x)
    prior=guest_employee_socket_proof(normalized,expected_image,p["base_id"],full=True)
    d=FULL_SIDE_SOCKET.lstat();need(FULL_SIDE_SOCKET.resolve()==FULL_SIDE_SOCKET and stat.S_ISDIR(d.st_mode) and d.st_uid==d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o710)
    da=os.getxattr(FULL_SIDE_SOCKET,"system.posix_acl_access");need(len(da)==44)
    tag,perm,proxy=struct.unpack_from("<HHI",da,12);need(tag==2 and perm==1 and 0<proxy<2**32-1 and proxy!=EMPLOYEE_UID and da==acl(proxy,7,1))
    sock=FULL_SIDE_SOCKET/"portal.sock";st=sock.lstat();sa=os.getxattr(sock,"system.posix_acl_access")
    need({x.name for x in FULL_SIDE_SOCKET.iterdir()}=={"portal.sock"} and stat.S_ISSOCK(st.st_mode) and st.st_uid==st.st_gid==EMPLOYEE_UID and stat.S_IMODE(st.st_mode)==0o660 and sa==acl(proxy,6,6))
    return dict(full=p,primary=prior,side_socket_device=st.st_dev,side_socket_inode=st.st_ino,side_acl_sha256=hashlib.sha256(da+sa).hexdigest())
def full_reader_proof(mounts,expected_image,expected_id,emergency=False):
    binds=[x for x in mounts if x["type"]=="bind"];tmp=[x for x in mounts if x["type"]=="tmpfs"]
    need({x["destination"]:x["rw"] for x in binds}==FULL_READER_MOUNTS and len(binds)==6 and tmp in ([],[dict(type="tmpfs",source="",destination="/tmp",rw=True)]))
    src={x["destination"]:x["source"] for x in binds};p=(emergency_state_proof(expected_image) if emergency else full_state_proof(expected_image));need(p["reader_id"]==expected_id)
    need(src=={"/worker-code":str(FULL_WORKER_STATE/"code"),"/sales-legacy-source":str(FULL_WORKER_STATE/"legacy"),"/run/sales-full-reader-proof":str(FULL_WORKER_STATE/"reader-proof"),"/mnt/wokker-db-secure/socket":"/mnt/wokker-db-secure/socket",str(FULL_READER_SOCKET):str(FULL_READER_SOCKET),"/sales-core-normalized-reader":str(FULL_CURRENT)})
    d=FULL_READER_SOCKET.lstat();sock=FULL_READER_SOCKET/"reader.sock";st=sock.lstat()
    need(FULL_READER_SOCKET.resolve()==FULL_READER_SOCKET and stat.S_ISDIR(d.st_mode) and d.st_uid==10008 and d.st_gid==EMPLOYEE_UID and stat.S_IMODE(d.st_mode)==0o2750
      and {x.name for x in FULL_READER_SOCKET.iterdir()}=={"reader.sock"} and stat.S_ISSOCK(st.st_mode) and st.st_uid==10008 and st.st_gid==EMPLOYEE_UID and stat.S_IMODE(st.st_mode)==0o660)
    need((st.st_dev,st.st_ino)==(p["reader_socket_device"],p["reader_socket_inode"]))
    return dict(full=p,reader_socket_device=st.st_dev,reader_socket_inode=st.st_ino)
def profile(row,vault,expected_id,expected_image,expected_name):
    need(row["Id"]==ident(expected_id) and row["Image"]==image(expected_image)
         and row["Name"]==expected_name and re.fullmatch("/[A-Za-z0-9_.-]{1,120}",expected_name))
    h=row["HostConfig"];c=row["Config"]
    need(h["NetworkMode"]=="none" and h["ReadonlyRootfs"] is True and h["Privileged"] is False
         and not h.get("PortBindings") and not h.get("PublishAllPorts") and not h.get("CapAdd")
         and {v.upper() for v in h["CapDrop"]}=={"ALL"} and (any(x in h["SecurityOpt"] for x in ("no-new-privileges:true","no-new-privileges=true")) or expected_name in (FULL_SIDE_NAME,FULL_READER_NAME) and h["SecurityOpt"]==["no-new-privileges"])
         and h["RestartPolicy"]["Name"] in ("","no") and not h.get("Devices") and not h.get("DeviceRequests")
         and not h.get("DeviceCgroupRules") and h.get("PidMode","") in ("","private")
         and h.get("IpcMode","") in ("","private","none") and h.get("UTSMode","") in ("","private")
         and not h.get("VolumesFrom") and not h.get("Links") and not h.get("ExtraHosts")
         and re.fullmatch("[1-9][0-9]*(?::[1-9][0-9]*)?",c["User"]))
    side=expected_name==FULL_SIDE_NAME;reader=expected_name==FULL_READER_NAME
    emergency=False  # emergency two-peer is a separately reviewed source variant
    full=expected_name==EMPLOYEE_NAME and (FULL_STATE/"applied.json").exists()
    android=(expected_name==EMPLOYEE_NAME or side) and any(x["Destination"]=="/run/public_employee_android_runtime.py" for x in row["Mounts"])
    ui=(expected_name==EMPLOYEE_NAME or side) and any(x["Destination"]=="/run/public_employee_sales_ui_runtime.py" for x in row["Mounts"])
    sales=(expected_name==EMPLOYEE_NAME or side) and (ui or any(x["Destination"]=="/run/public_employee_sales_durable_runtime.py" for x in row["Mounts"]))
    guest=android and any(x["Destination"]=="/run/public_employee_guest_held_runtime.py" for x in row["Mounts"])
    if side:need(guest and c["Entrypoint"]==["python"] and c["Cmd"]==["-I","-B","/run/public_employee_full_sales_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json","--android-receipt","/run/wokker-android-receipt/android.json","--guest-assets-receipt","/run/wokker-guest-assets-receipt/guest.json","--full-peer-receipt","/run/sales-full-portal-proof/peer.json","--sidecar-http"])
    elif reader:need(c["User"]=="10008:11008" and c["Entrypoint"]==["python"] and c["Cmd"]==["-I","-B","/worker-code/private_reader_runtime.py"] and row["State"]["Running"] is True and h.get("AutoRemove") is True
      and h["Memory"]==384*2**20 and h["NanoCpus"]==1000000000 and h["PidsLimit"]==32
      and set(h.get("Tmpfs") or {})=={"/tmp"} and set(h["Tmpfs"]["/tmp"].split(",")) in ({"rw","noexec","nosuid","nodev","size=16m"},{"rw","noexec","nosuid","nodev","size=16777216"}))
    elif guest:need(c["Entrypoint"]==["python"] and c["Cmd"]==["-I","-B",PANEL_RUNTIME if full else "/run/public_employee_guest_held_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json","--android-receipt","/run/wokker-android-receipt/android.json","--guest-assets-receipt","/run/wokker-guest-assets-receipt/guest.json"])
    elif android:need(c["Entrypoint"]==["python"] and c["Cmd"]==["-I","-B","/run/public_employee_android_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json","--android-receipt","/run/wokker-android-receipt/android.json"])
    elif ui:need(c["Entrypoint"]==["python"] and c["Cmd"]==["-I","-B","/run/public_employee_sales_ui_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json"])
    durable=not sales and expected_name==EMPLOYEE_NAME and any(x["Destination"]=="/run/public_employee_durable_runtime.py" for x in row["Mounts"])
    public=expected_name in PUBLIC_NAMES or side
    public_dir=PUBLIC_SOCKET_DIR if expected_name==PUBLIC_NAME else FULL_SIDE_SOCKET if side else EMPLOYEE_SOCKET_DIR
    public_uid=PUBLIC_UID if expected_name==PUBLIC_NAME else EMPLOYEE_UID
    if public:
        need(row["State"]["Running"] is True and c["User"]==f"{public_uid}:{public_uid}" and h.get("AutoRemove") is True and set(h.get("Tmpfs") or {})=={"/tmp"}
             and set(h["Tmpfs"]["/tmp"].split(",")) in ({"rw","noexec","nosuid","nodev","size=16m"},{"rw","noexec","nosuid","nodev","size=16777216"}))
    if side or full:need(h["Memory"]==512*2**20 and h["NanoCpus"]==1000000000 and h["PidsLimit"]==64)
    env=c.get("Env") or []
    names=[]
    for item in env:
        name,sep,value=item.partition("=");need(sep and re.fullmatch("[A-Za-z_][A-Za-z_0-9]*",name))
        need(not re.search(r"IIKO|VENDOR|YANDEX|TELEGRAM|PROXY|SSLKEYLOGFILE|LD_PRELOAD|DOCKER|SSH|S3_|API_KEY|CLIENT_SECRET",name,re.I))
        need(not re.search(r"api-ru\.iiko\.services|iiko-admission|iiko-core|/egress|docker\.sock",value,re.I))
        names.append(name)
    need(len(names)==len(set(names)))
    mounts=[]
    for x in row["Mounts"]:
        t=x["Type"];dst=x["Destination"];need(t in ("bind","tmpfs") and type(x["RW"]) is bool and Path(dst).is_absolute())
        need(not any(re.search(r"iiko|credential|admission|egress|docker\.sock",part,re.I) for part in Path(dst).parts))
        if t=="bind":
            if full and dst in PANEL_MOUNTS:
                need(x["Source"]==PANEL_MOUNTS[dst] and x["RW"] is False);source=PANEL_MOUNTS[dst]
            elif public and x["Source"]==str(public_dir):
                need(dst==str(public_dir) and x["RW"] is True);source=str(public_dir)
            elif (reader or side) and x["Source"]==str(FULL_READER_SOCKET):
                need(dst==str(FULL_READER_SOCKET) and x["RW"] is reader);source=str(FULL_READER_SOCKET)
            elif reader and x["Source"]==str(FULL_CURRENT):
                need(dst=="/sales-core-normalized-reader" and x["RW"] is False);source=str(FULL_CURRENT)
            elif guest and x["Source"]==str(GUEST_RUN):
                need(dst=="/run/wokker-guest-assets-receipt" and x["RW"] is False);source=str(GUEST_RUN)
            elif android and x["Source"]==str(ANDROID_RUN):
                need(dst=="/run/wokker-android-receipt" and x["RW"] is False);source=str(ANDROID_RUN)
            elif ui and x["Source"]==str(UI_RUN):
                need(dst=="/run/wokker-sales-ui-receipt" and x["RW"] is False);source=str(UI_RUN)
            elif sales and x["Source"]==str(SALES_RUN):
                need(dst=="/run/wokker-employee-sales-receipt" and x["RW"] is False);source=str(SALES_RUN)
            elif durable and x["Source"]==str(DURABLE_RUN):
                need(dst=="/run/wokker-employee-receipt" and x["RW"] is False);source=str(DURABLE_RUN)
            else:source=safe_source(x["Source"],vault)
        else:source=x.get("Source","");need(source=="")
        mounts.append(dict(type=t,source=source,destination=dst,rw=x["RW"]))
    mounts.sort(key=lambda x:x["destination"]);need(len({x["destination"] for x in mounts})==len(mounts))
    need(set((row.get("NetworkSettings") or {}).get("Networks") or {})<={"none"})
    stable=dict(id=expected_id,image=expected_image,name=expected_name,config=c,host=h,mounts=mounts)
    if expected_name==PUBLIC_NAME:stable["public_socket_proof"]=public_socket_proof(mounts)
    elif side:stable["public_socket_proof"]=full_side_proof(mounts,expected_image,expected_id)
    elif reader:stable["public_socket_proof"]=full_reader_proof(mounts,expected_image,expected_id,emergency=True) if emergency else full_reader_proof(mounts,expected_image,expected_id)
    elif guest and full:stable["public_socket_proof"]=full_primary_proof(mounts,expected_image,expected_id)
    elif guest:
        stable["public_socket_proof"]=guest_employee_socket_proof(mounts,expected_image,expected_id,full=full)
        if full:
            x=full_state_proof(expected_image);need(x["base_id"]==expected_id);stable["full_sales_proof"]=x
    elif android:stable["public_socket_proof"]=android_employee_socket_proof(mounts,expected_image,expected_id)
    elif ui:stable["public_socket_proof"]=ui_employee_socket_proof(mounts,expected_image,expected_id)
    elif sales:stable["public_socket_proof"]=sales_employee_socket_proof(mounts,expected_image,expected_id)
    elif durable:stable["public_socket_proof"]=durable_employee_socket_proof(mounts,expected_image,expected_id)
    elif expected_name==EMPLOYEE_NAME:stable["public_socket_proof"]=employee_socket_proof(mounts,expected_image)
    return dict(id=expected_id,image=expected_image,name=expected_name,inspect_sha256=sha(stable),mounts_sha256=sha(mounts))
def validate_proof(doc,scope_pin,owner_pin,expiry,t):
    need(set(doc)=={"version","action","checked_at","expires_at","scope_sha256","owner_sha256","containers"}
         and doc["version"]==1 and doc["action"]=="CORE_COEXIST_NATIVE_PORTAL_ONLY"
         and doc["scope_sha256"]==pin(scope_pin) and doc["owner_sha256"]==pin(owner_pin)
         and timedelta(0)<=t-utc(doc["checked_at"])<=timedelta(minutes=10) and utc(doc["expires_at"])==expiry
         and t<expiry<=utc(doc["checked_at"])+timedelta(hours=2))
    arr=doc["containers"];need(type(arr)is list and 1<=len(arr)<=4 and len({x["id"] for x in arr})==len(arr))
    need(sum(x.get("name") in PUBLIC_NAMES for x in arr)<=1)
    names={x.get("name") for x in arr}
    if names.intersection({FULL_SIDE_NAME,FULL_READER_NAME}):need(names=={EMPLOYEE_NAME,FULL_SIDE_NAME,FULL_READER_NAME} and len(arr)==3)
    for x in arr:
        need(set(x)=={"id","image","name","inspect_sha256","mounts_sha256"});ident(x["id"]);image(x["image"])
        pin(x["inspect_sha256"]);pin(x["mounts_sha256"]);need(re.fullmatch("/[A-Za-z0-9_.-]{1,120}",x["name"]))
    return {x["id"]:x for x in arr}
class Guard:
    def __init__(self,vault,allowed=None):
        self.vault=vault;self.allowed=allowed or {};self.worker=None;self.retirement=False;self.retiring=set();self.retired=set()
    def allow_public_retirement(self):
        self.retirement=not any(x.get("name") in (FULL_SIDE_NAME,FULL_READER_NAME) for x in self.allowed.values())
    def __call__(self,docker,extra=(),worker=None):
        raw=docker("ps","-aq","--no-trunc").decode().splitlines();ids=set(raw)
        need(len(ids)==len(raw) and all(ident(x) for x in ids) and not self.retired.intersection(ids))
        missing=set(self.allowed)-ids
        need(not missing or (self.retirement and all(self.allowed[x]["name"] in PUBLIC_NAMES for x in missing)))
        self.retired.update(missing)
        new=ids-set(self.allowed)-set(extra)
        need(set(extra)<=ids)
        for cid in extra:
            row,=json.loads(docker("inspect",cid));h=row["HostConfig"]
            need(row["Id"]==cid and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] is True and h["Privileged"] is False and not h.get("PortBindings"))
        if worker is None:need(not new)
        else:
            need(len(new)<=1)
            for x in new:
                row,=json.loads(docker("inspect",x))
                need(row["Id"]==x and row["Name"]==worker[0] and row["Image"]==worker[1] and row["HostConfig"]["NetworkMode"]=="none"
                     and row["HostConfig"]["ReadonlyRootfs"] and not row["HostConfig"]["Privileged"] and not row["HostConfig"]["PortBindings"])
                need(self.worker is None or self.worker==x);self.worker=x
        for cid,expected in self.allowed.items():
            if cid not in ids:continue
            row,=json.loads(docker("inspect",cid))
            if self.retirement and expected["name"] in PUBLIC_NAMES and row["State"]["Running"] is False:
                h=row["HostConfig"];need(row["Id"]==cid and row["Name"]==expected["name"] and row["Image"]==expected["image"]
                  and h["NetworkMode"]=="none" and h["AutoRemove"] is True and h["ReadonlyRootfs"] is True and h["Privileged"] is False
                  and not h.get("PortBindings"));self.retiring.add(cid);continue
            need(cid not in self.retiring and profile(row,self.vault,cid,expected["image"],expected["name"])==expected)
        return True

def installed(op,r,c,guard):
    m=r.stage_module(c["stage_helper"]);w=op.path(c["work"])
    m.source(op.path(c["bridge"]),False)
    need(op.output("git","-C",w/"source","rev-parse","HEAD").decode().strip()==m.REV
         and not op.output("git","-C",w/"source","status","--porcelain","--untracked-files=no")
         and not (w/"kit/empty.env").read_bytes())
    def docker(*a,**kw):return op.output("docker","--config",w/"cli","--host=unix:///var/run/docker.sock",*a,**kw)
    def eng(*a,**kw):return docker(*a,**kw).decode().strip()
    def stack(*a,**kw):return docker("compose","-p",m.PROJECT,"--env-file",w/"kit/empty.env","-f",w/"kit/compose.json",*a,**kw)
    need(eng("version","--format","{{.Server.Version}}")=="26.1.5+dfsg1"
         and eng("compose","version","--short").removeprefix("v")=="2.26.1-4")
    guard(docker)
    ids=op.decode((w/"kit/images.json").read_bytes())
    m.config_check(w,ids,op.decode((w/"kit/compose.json").read_bytes()),op.decode(stack("--profile","off","config","--format","json")))
    for role,ident in ids.items():need(eng("image","inspect","-f","{{.Id}}",f"{m.PROJECT}/{role}:{m.REV}")==ident)
    data=op.path(Path(c["vault"])/"iiko-admission-off/ledger")
    need(data.stat().st_uid==999 and (data/"PG_VERSION").read_text().strip()=="17"
         and (data/".gate-installed").read_text().strip()=="wokker-iiko-off-v1" and data.stat().st_dev==Path(c["vault"]).stat().st_dev)
    vols={x["Name"]:x for x in op.decode(docker("volume","inspect",m.DATA,m.SOCKET))}
    need(all(v["Driver"]=="local" and v["Scope"]=="local" and v["Labels"]["wokker.iiko.off"]==m.REV for v in vols.values()))
    need(vols[m.DATA]["Options"]=={"type":"none","o":"bind","device":str(data)}
      and vols[m.SOCKET]["Options"]=={"type":"tmpfs","device":"tmpfs","o":"uid=999,gid=999,mode=0755,size=16m,nosuid,nodev,noexec"})
    return m,ids,docker,eng,stack


def setup_gate(rr,c,guard):
    m=rr.stage_module(c["stage_helper"]);w=rr.path(c["work"])
    m.source(rr.path(c["bridge"]),False)
    need(rr.out("git","-C",w/"source","rev-parse","HEAD")==m.REV and
         not rr.out("git","-C",w/"source","status","--porcelain","--untracked-files=no") and not (w/"kit/empty.env").read_bytes())
    def docker(*a):return rr.run("docker","--config",w/"cli","--host=unix:///var/run/docker.sock",*a)
    def eng(*a):return docker(*a).decode().strip()
    def stack(*a):return docker("compose","-p",m.PROJECT,"--env-file",w/"kit/empty.env","-f",w/"kit/compose.json",*a)
    ids=json.loads((w/"kit/images.json").read_bytes())
    m.config_check(w,ids,json.loads((w/"kit/compose.json").read_bytes()),json.loads(stack("--profile","off","config","--format","json")))
    for role,ident in ids.items():need(eng("image","inspect","-f","{{.Id}}",f"{m.PROJECT}/{role}:{m.REV}")==ident)
    cid=stack("ps","-q","ledger").decode().strip()
    need(re.fullmatch("[a-f0-9]{64}",cid));guard(docker,{cid})
    if "ledger_cid" in c:need(c["ledger_cid"]==cid)
    r,=json.loads(docker("inspect",cid));h=r["HostConfig"]
    need(r["Image"]==ids["ledger"] and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] and not h["Privileged"] and not h["PortBindings"]
         and not h["CapAdd"] and {v.upper() for v in h["CapDrop"]}=={"ALL"} and "no-new-privileges:true" in h["SecurityOpt"]
         and h["RestartPolicy"]["Name"] in ("","no") and r["State"]["Running"] is True)
    need({(v["Name"],v["Destination"],v["RW"]) for v in r["Mounts"] if v["Type"]=="volume"}
         =={(m.DATA,"/var/lib/postgresql/data",True),(m.SOCKET,"/var/run/postgresql",True)})
    need(all(v["Type"] in ("volume","tmpfs") for v in r["Mounts"]))
    data=rr.path(str(rr.path(c["vault"])/"iiko-admission-off/ledger"))
    need(eng("exec",cid,"stat","-Lc","%d:%i","/var/lib/postgresql/data")==f"{data.stat().st_dev}:{data.stat().st_ino}"
         and eng("exec",cid,"stat","-fc","%T","/var/run/postgresql")=="tmpfs")
    cpu,period,memory,pids=map(int,eng("exec",cid,"cat","/sys/fs/cgroup/cpu.max","/sys/fs/cgroup/memory.max","/sys/fs/cgroup/pids.max").split())
    need(2*cpu==3*period and memory==1536*2**20 and pids==96)
    return m,ids,cid,docker,stack

def dock(work,*args):
    import subprocess
    w=Path(work);need(w.is_absolute() and w.resolve()==w)
    p=subprocess.run(["docker","--config",str(w/"cli"),"--host=unix:///var/run/docker.sock",*args],
        env={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C"},stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=10)
    need(p.returncode==0);return p.stdout
def actual(vault,work,cid,img,name):
    row,=json.loads(dock(work,"inspect",ident(cid)))
    return profile(row,vault,cid,img,name)
def actual_full_cohort(vault,work,primary_id,side_id,reader_id,img):
    need((FULL_STATE/"applied.json").exists() and (EMERGENCY_STATE/"applied.json").exists())
    req=((primary_id,EMPLOYEE_NAME),(side_id,FULL_SIDE_NAME),(reader_id,FULL_READER_NAME))
    need(len({x[0] for x in req})==3)
    records={cid:actual(vault,work,cid,img,name) for cid,name in req}
    visible=dock(work,"ps","-aq","--no-trunc").decode().splitlines();need(set(visible)==set(records) and len(visible)==3)
    return records
def materialize(output,scope,owner,checked,expires,vault,work,parts):
    need(os.geteuid()==0 and len(parts)%5==0 and 5<=len(parts)<=20)
    entries=[]
    for i in range(0,len(parts),5):
        cid,img,name,config_pin,mount_pin=parts[i:i+5]
        rec=actual(vault,work,cid,img,name)
        need(rec["inspect_sha256"]==pin(config_pin) and rec["mounts_sha256"]==pin(mount_pin))
        entries.append(rec)
    d=dict(version=1,action="CORE_COEXIST_NATIVE_PORTAL_ONLY",checked_at=checked,expires_at=expires,scope_sha256=scope,owner_sha256=owner,containers=entries)
    validate_proof(d,scope,owner,utc(expires),datetime.now(timezone.utc))
    p=Path(output);need(p.parent==Path("/dev/shm") and p.resolve()==p)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(enc(d));w.flush();os.fsync(w.fileno())
    print("CORE_NATIVE_PORTAL_COEXISTENCE_PROOF "+sha(d))
if __name__=="__main__":
    import sys
    os.umask(0o077)
    try:
        if len(sys.argv)==1:print("CORE_NATIVE_PORTAL_COEXISTENCE_OFF")
        elif len(sys.argv)==7 and sys.argv[1]=="--snapshot":
            need(os.geteuid()==0)
            x=actual(*sys.argv[2:]);print("CORE_NATIVE_PORTAL_REVIEW "+x["inspect_sha256"]+" "+x["mounts_sha256"])
        elif len(sys.argv)==8 and sys.argv[1]=="--snapshot-full-cohort":
            need(os.geteuid()==0);q=actual_full_cohort(*sys.argv[2:]);print("CORE_FULL_SALES_COHORT_REVIEW_NO_PROVIDER",sha(q))
        elif len(sys.argv)>=14 and sys.argv[1]=="--materialize":materialize(*sys.argv[2:9],sys.argv[9:])
        else:raise ValueError("HOLD")
    except BaseException:
        print("CORE_NATIVE_PORTAL_COEXISTENCE_HOLD_NO_PROVIDER");raise SystemExit(78) from None
