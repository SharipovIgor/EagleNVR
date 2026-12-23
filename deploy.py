"""Migrate the supported Camera Gateway layouts to Eagle AI NVR."""
import contextlib
import hashlib
import ipaddress
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time

BASE = Path(__file__).resolve().parent
ORIGINAL = {'README-EAGLE.md': ['2c4fe771c6ba6e5f0d403b0ad3aa9f875fca3f523e5f939a6df46281494baffb',
                     'abc02e71de30b9a6de050227e08ef11c73a250480b3e34f81bebbe188bd441c3',
                     'ee12c20b2d96b50050aef45b6597943c0cce943be4275acf6c45f3fb7f17c2b1',
                     'd16431ce65176babc317d14a4fd7f15dc433a17d315daf93e023e10475a8f22a',
                     '8283b283cba8fc739f2b16155da026abd2ae5ed724f8e043372cc858a1f4ee82',
                     '957a72fa23197a84c019701fd102ad2d16df2885c2b08eda7c90d157ba50b0bd',
                     'f25a4eb2db0d276996c2f01305b63ba4a7283eff1c8377d4faccc0fcc5d83589'],
 'README.md': ['241058bb754dd885c754d670a44409a5f2f447b1483f53dabe0e82e865a27d7f'],
 'deploy.py': ['880ccda1f72f3b14f0a363ba9c96fd6901fc893aa66434ab3b6d0e1f65a09c8b',
               'b8a61df0fac13983ad5eccd189b68c87b5b0122291c0dfb8141ebf2848b15ff0',
               '5d638b5268759f3c1792a1f4bf1e5b82bc5a9aabcebca011c402c8d17f4f8040',
               'c3dbbbf7b37aafbac2839034408ce81b9db54c56fe89d1e01a9ea0d4079e559c',
               '8e089c7d0d09e9ae6be5f4ab43a11b3f00736284fae750d8b0c8b21385821e7e',
               'c8621a60017a67108a0b9871bbec1e3d27cce036801f68d756d64c14253f8e36',
               '642387fb4c6311d57d14913e520e1a14e6e1408a11070cce68c47ee2e3a28c86',
               '6667cc9f81169bbdb56dacdf57b63ca9502d13015413609336fcbb75a2cb339e'],
 'eagle/api.py': ['34018f13e22738f94713d5832c7d4144f8440af4761e0691d2b90e05067112e8'],
 'eagle/app.css': ['f43e6228095971b86caef90290f60ef9c8705bdf3b622b69b807b422040ac895',
                   'c8ce46a2c5ae82b5b992ddb316dd51d55ec439033fadc40fc1eb8da50d1caa25',
                   '8e3428c7c7669049b6ceb54e3d563fdd074eaac8fefc915c52b0fc48abc6be3b'],
 'eagle/app.js': ['61f052c90c03a167ce38fc3cca6ec8deefab3177c32aaeebc9c8974e27e03383',
                  '086838a569bdd3aae9044b2840475937887ea9583dc78fa1b537e412ad4c4278'],
 'eagle/backup.py': ['4a3011d8eee13228c6669af98949b0d5188aaeff9a3152de3ec9905d431f0ff7'],
 'eagle/eagle.svg': ['9736059a3c08829f2ca8253c1452fd8352572e3c34c67fb18de42ffa88896c84'],
 'eagle/link.py': ['7c359ac7acb290ef1a6117b6ec81394cab34ccd2930f1993c4b8f2cd46c9fddf'],
 'eagle/media.py': ['f9331ca9730a616f88276cf9b34aad0b53dda5208c60070a3cd13a5a2178ec16'],
 'eagle/onvif.py': ['3b0c49f44c63fb638eb2d746e7611d5b742f3cffadcc9e8193dbe38f95590f2f',
                    '89f99556d82c7161bc4a0ae50180074babaccd84bd657653c99e0af67ce3fe04'],
 'eaglectl.py': ['6e610544e7c8cf8e5638113f9d1df26ab2a06b9609888ecdaa63e255b595d3dd'],
 'install.sh': ['1164b485ddfec21ba4351c15d6880eabe0627134637f88f032ef08aa6d8e5ce1',
                'b1a1dfe6d09b564f21516b9a2cef2552b99f1068925dc539b488346ed9c7210f'],
 'launch.sh': ['509744baeab588196db66b71de970e22e6a5ca79419d515fda40e2c03813830f'],
 'rtp_publish.py': ['30cff1f2e0969e5c089e38de5c0ca23a29e345ef6adb6b71baa67dcda7e8d5e0'],
 'security_center.py': ['0ad58ff35e0efd4b867bc964cd53a47fd8e647b92713026c1d55460153b05bb5',
                        '99f889a5a9e18dcfea03bbf7fa369e440de9b8a811458bc8f53f0213d3a827f1'],
 'start.sh': ['c62b285df8996fda06839503a45a2bd65cdcb71b8f27a6c597a06d4bff7743bd'],
 'system_network.py': ['564cf4e4f39521ee5d7712b31b5c4196e3b2f81ac37e4bffa68734719d1d73bd'],
 'test_gateway.py': ['16858aeef43f98c55d4c270ed16f0f97495afd1e850a4ea2bf92045cf1be986d'],
 'universal.py': ['cb5d5e6ab1d387fa26ebde8c38b52f65d6fc8d8f9f4b1434a99bfed20d63d85e',
                  'ce877dcb99196d0aab9a5b738863b8c0d1282d73624b75dc06cbc6caf4aff739',
                  '4a16d6d709a77b0336c58e9b9798c525a3d308eb5c98876141f4ae4b7b72299b',
                  'aed0336bb379d46de53880fa2f1eec91274548b8c3c2a29c50655dedcffed240'],
 'upgrade.sh': ['38dce437fbd734f7ddc940a5d7e79d6fd106c4ea762c11cbd808fbc3fd68a3df'],
 'web.html': ['a727ad1141dc22dec4019243d6dd64d87181113d0c6561423d3969f77c3d71c0',
              'e82ec711e76e69c868ac5ee343d27465cb916bbca81955d6942e8f05cce38300',
              'a45008c4f5f892a2817cade010cd42727cbd174e13a59305817ea1ec1391b947',
              'e4d84c50973bca730966f01fc1277b3424a9cc544022cb6de2a530076fc7621b',
              '24d08240bd2d38ecc267769a84d677dc19b1937a0fea99cb17542bc8bdaac151',
              '3ea4f6f8724468145aae91023df1f0b43cb75bbc547cc2cd73c4f18d0962676f',
              '83b77bb3c787ba99402d8048bbb4e92e69ae28d91d65e139e471eee2356e0e7b',
              'f5c9cd30a885cacc258e536e9213b3a74c2c618d2e3b76303fbf6bc761d046f4',
              '0643d333e65bbd96592e51345603bc65bca69fe499e20803183c3437a3403a7e'],
 'web.py': ['14b92dd3ff5fc284ad3f5daa48f7ec14c3e9fdfb248221f881dbc934614f197d',
            '7118b73387cad275b9c2e35cd5d7dd8fa0788ecc892518d7f1020f4d8f681fc6',
            '9af16520e6d67dd84423fe4994a2818495ce9e27c07f8fe659dc01da8526fce7',
            'cd8db54dcd6d24e1b1cb4a0b12badb7f63ba736058b4c13e69f28510b7863c76',
            '6d4731a41369ddd2f9a7039af6ed26cd27febce54fe8fa0d94ad9e51e10e9b85',
            'c90ece6de14f7ae6c6c85aab2e18953757b1b9200947975ba4a90e68f610f231',
            '47d0a393909301022eefbfa80f2af484ecac62e5556b890d787b0531866738c7',
            'c37b5d30a90ec21f3682d6cd5939b43da49753dd0727367b867588c07a0b15b1']}
ORIGINAL.setdefault('web.py', []).append('58f829cde65a35dc9ffac7caece680daf1ea8e2c9912b8f20e8b04462d2aae9b')
ORIGINAL.setdefault('system_network.py', []).append('df17534e5f7e4c196946f0fc6e8d6a3e88a2d1af757828e127384000b7d2dca8')
ORIGINAL.setdefault('eagle/linux_auth.py', []).append('d810ec7a6fab3cd72202395d1fd8dbb446d3061e696ba6694a4e157a340a370c')
ORIGINAL.setdefault('web.html', []).append('a672c66a9382b9bf2f389592adf9d7dcc6a60df4f600f3e30618cd6474a62fe6')
ORIGINAL.setdefault('eagle/api.py', []).append('cea4203c2facb027c9301ce65255f8d487d8adf3eb641cd23879c8ed58ee65ce')
ORIGINAL.setdefault('eagle/app.css', []).append('b9137e54883ff59d4877ec55dac9db994950b652a65ec7c3b010c6c8e2124dff')
ORIGINAL.setdefault('eagle/app.js', []).append('8cde8461b9d4fddf8fe30f9e884507ac0275a7e03f0bf3339962383bd838e9f0')
ORIGINAL.setdefault("deploy.py", []).append("86be0fb6022f2d8f56f9771a0b5f2957a5ddeaa0f15c99dc21a0d4b90c5cb144")
FILES = ['eagle/table-menus.js','eagle/alerts.py','eagle/storage_monitor.py','eagle/theme.js','eagle/themes.css','eagle/sftp_archive.py','eagle/sftp_service.py','eagle/playback_cache.py','eagle/alarm_rules.py','eagle/storage_health.py','eagle/recording_schedule.py','eagle/display.js','eagle/workspaces.js','eagle/workspaces.css'] + ['eagle/transport.py','eagle/whep.py','eagle/session.py', 'eagle/nas.py', 'host/worker.py', 'host/install.sh', 'host/install-login.sh', 'test_411.py'] + ['web.py','system_network.py','eagle/linux_auth.py','eagle-host.py','test_release.py','test_gateway.py',
 'web.html',
 'start.sh',
 'launch.sh',
 'security_center.py',
 'rtp_publish.py',
 'universal.py',
 'deploy.py',
 'upgrade.sh',
 'install.sh',
 'restore.sh',
 'setup-ai.sh',
 'eaglectl.py',
 'bin/mediamtx',
 'bin/LICENSE-mediamtx',
 'README-EAGLE.md',
 'test_eagle.py',
 'eagle/__init__.py',
 'eagle/ai.py',
 'eagle/api.py',
 'eagle/app.css',
 'eagle/app.js',
 'eagle/backup.py',
 'eagle/eagle.svg',
 'eagle/manifest.webmanifest',
 'eagle/media.py',
 'eagle/models/LICENSE',
 'eagle/models/coco_labels.txt',
 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess.tflite',
 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess_edgetpu.tflite',
 'eagle/runtime.py',
 'eagle/state.py',
 'eagle/sw.js',
 'updates/__init__.py','updates/releases.py','VERSION',
 'updates/camera-gateway-updates.service.in',
 'updates/camera-gateway-updates.socket.in',
 'updates/install-service.sh',
 'updates/updates.css',
 'updates/updates.js',
 'updates/worker.py',
 'webssh/LICENSE-addon-fit',
 'webssh/LICENSE-websockets',
 'webssh/LICENSE-xterm',
 'webssh/__init__.py',
 'webssh/addon-fit.js',
 'webssh/terminal.css',
 'webssh/terminal.js',
 'webssh/terminal.py',
 'webssh/websockets-16.0-py3-none-any.whl',
 'webssh/xterm.css',
 'webssh/xterm.js',
 'eagle/onvif.py',
 'eagle/link.py',
 'eagle/commission.py']

# Version 1.0.0 is a supported source for the 1.0.1 upgrade.
FILES += ['eagle/deferred.py', 'eagle/detection_schedule.py', 'eagle/video_decode.py', 'eagle/recognition.py', 'eagle/identities.py', 'eagle/motion_roi.py']
for _name,_digest in {'README-EAGLE.md': '8004d57992225e709fb181be24c379997e96710f11d3d66b425d515f0824b8d5', 'VERSION': '86f0555bccd069ac54e4c54a19a0f1aed9d328e13aa34aa090f3f3d43aaad441', 'bin/LICENSE-mediamtx': 'ecae73b0a23185a35a1222edc0aae5245bb9739420bad0125b0c42e935301a80', 'bin/mediamtx': 'dba1aa55962ef70e9bfbed3d4c51cdb2121a289482461a098df48ee1fdc90acf', 'deploy.py': 'ad5493b580bb13a563c8c4ff36cc9f8f5aba1ce93445c79eee7d66e1abb4d12a', 'eagle-host.py': '09be1dad81a69d5cba7d772afeb8e75147de10736cf1f15c588f52ffc3ad585b', 'eagle/__init__.py': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 'eagle/ai.py': 'eba711dccef865eda07d8b72c113b8bdb5aa5c1bd175d06bcbd7bb924cd25e55', 'eagle/api.py': '25f9d67e377d2d060f56641a890f95e0c5d9f033227558d18e713f9bccbe00f0', 'eagle/app.css': 'd9dee9aa8e83529b85848fe4f1237a11658db3e937d813bcedcbeacd3499b120', 'eagle/app.js': '5e592946afc76c8627954ae67ada155a22610d7d66231cac4c28e7148b4abe90', 'eagle/backup.py': 'f31abc417bfc5dc87109fbda30ad94c1026777378a60212c8ee0e01fb60eca86', 'eagle/commission.py': 'd3e5c7007422ff750a15a60a97b7da17efb247a726af212516d6d2d6d1a712b8', 'eagle/eagle.svg': '23b84b5bf301a6ae5ea76ad2bf6339a607d98e435502afd0b42d41501256cd01', 'eagle/identities.py': 'a36fedb8ffdddb5b60bdb00efc5a99b9f629cc477d05d9c9b46a9e3cfe068916', 'eagle/link.py': '4d1625f482142716e884e9d7d04af1f1f2471fec73e0e05a0476e89f054dd493', 'eagle/linux_auth.py': 'f323b9a205aa2bb0ea7aa1c431ea47fb3dc9d68558787d329ff1beb49bf5ac6b', 'eagle/manifest.webmanifest': '164ded3b707d963fe166a4542c867857f08e287d3ad0aa977aa035e6b7f40078', 'eagle/media.py': '3e5ac4a08df40e4138ec61d1fc2a54210f3f2c2fcffe47f336152afd352d27c7', 'eagle/models/LICENSE': 'f9946796a8a5bd5981565142fa42e3b0cc36aef6f80e86beaf5905b3c0fef1b5', 'eagle/models/coco_labels.txt': 'dc183f003fc753c4c43fae6fdf7f387559449573f13fa32e517fb7453fd380f1', 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess.tflite': '42fb3d70ffb7bb37dd518f730f7be784b831c2078f30c497d0019cc2e987fa26', 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess_edgetpu.tflite': 'b94e2d58222c32f31062c7604e10488e2aba9259ab77462039476a3ba4597fef', 'eagle/nas.py': '0fb5ef5561c697e503f4f8ecf3c237ebd7fc88fff1674423a11976fe913936e7', 'eagle/onvif.py': '98798960e575808d8e7ee5c0de9cb97ca0807a7430fb8175e37a05178b9e2186', 'eagle/recognition.py': 'd1bca482e7ed70fe52eb8d4cb30e73add254a662580a93ca8c63d6ea921aba51', 'eagle/runtime.py': '51f0aa3b31f7d24449c28b1595f970b7e432665a912aaa8c4fda539b32a0f032', 'eagle/session.py': '53955d8febfeba2d4b362d2161a4bd0d906c72b169e0781c54b934bfc643ecd3', 'eagle/state.py': '6fea53897f183effafcfdab2dceea3b32070dfd3f26862528b8fdfc7cf607a11', 'eagle/sw.js': 'b1b42e2db487bd0fca5bef95d89103fc0b482f865dd86300915bf3c71801fc06', 'eagle/transport.py': '4619bcecbbd461e3c09e7073933e497de1e925d2fa3e10024b8ff8f3e006f600', 'eagle/whep.py': 'b4896a982953a3a8c2185c531e3ff72d98441ed0d0109a7bd903c093c41fa986', 'eaglectl.py': 'a91cd76c4031e8acf5193b1d4ff4847c2c58bc537a01ac7c121e68fe54cd178a', 'host/install-login.sh': '06e0ee8026597c46e78742428370fa94325fabbef3a808a2adce305f7c8b2a55', 'host/install.sh': '379a1e8d3c7daf42cd9e769be50e374b8c3a202c93324a5eaddf768a771eaa44', 'host/worker.py': '3bc3d91f49198039a5c7d688389f2b9e4d1c327c1fa8f260e2555671277bb0a7', 'install.sh': '7f2ba6861ac5aa07bdc806277af46a7e926b18dca0d5146492de66fff9b089ee', 'launch.sh': 'ed444ff33dc9ffedb07bf209a504643e9c430e879c2cc9fc41766f8e89a7b1d4', 'restore.sh': '01a6fc14cdbb75f473a6f801ef80f5cef0118c4e017c446b8b2135370d53c69c', 'rtp_publish.py': '586ac1df47fdc70c7456c8374012c3af0be5265ab62363d8a7d3a06960078bb6', 'security_center.py': 'c60795e47a84a7a85357d26526b83fc4141a2c550b2db314fa44463481a71ac3', 'setup-ai.sh': 'aa1f0e4c703a28f1abbf62c208d5b2711c4d4376987cc2b336153a77e261cb51', 'start.sh': 'db5bdc1df01777b659cb47a8389e72bef2c46e468036289ff38a68dd743b04f4', 'system_network.py': 'eba83cd434fa8fface7513612b3328d856583aece8c04f6ea339e9f075d5d448', 'test_411.py': '4600ca5bf457c6468f135dccff6e93244c9720b89f2618eb0ab2500f99a2ce8f', 'test_eagle.py': '81f399f9577ae2b0e81bbd3224cc7b3214cc5067e1b0329605bc4435e792555c', 'test_gateway.py': '7e036c6376c0ecb6d893019d83747ad05b8887c981fe3ee8a5f9057b59a8684e', 'test_release.py': '0c4f57a493bf1481f400db3354c334033c0593cbc87c61e11c2b84db6730cd84', 'universal.py': '5bd3c31200dca5a42d8364b84abe54cbc34c84f60b3a3942604ccc32c941881e', 'updates/__init__.py': 'b97b2306f6a9a23c602b09545d095057564df8ffd9b6274bc94749b66f8bc700', 'updates/camera-gateway-updates.service.in': '062fe58342c6e99f7490a5b3d479e9bbbdd34b4d1bcb742840a429c9f3fb163c', 'updates/camera-gateway-updates.socket.in': '7e846270d6189e80b229c7f60444d4421c5411577b7d46de3a9f9c9ba4a9b22c', 'updates/install-service.sh': '46562993f50863e89033261c3d5320510c587cbe703795d19f4168727cc9a799', 'updates/releases.py': '7280d621023199c0ddb5a9022942df914cc7b037488d486653524b3fd26efb63', 'updates/updates.css': '6adf6d03c9a65ae0478fea24f74da93354cbfdfb0617b557281b60773ae27bd4', 'updates/updates.js': 'ef559b5cc76eb01e912fdd50744b211d5835c4e313ce4c45890b3d3cbfdbb2f1', 'updates/worker.py': '63a59eab96dcb9bb64dc824a0f9cc3a02a5020ac3825ff4e3ac4caf4dcea9745', 'upgrade.sh': '39f2ed95099ac9ec4b977a427130d363b062461e44b31704806e51dde0474a23', 'web.html': '6be5ecb64d3865745e7f0dcc6b0b7334dd2c6de9905a5c31acb7bb7108abe397', 'web.py': '4d8a77d492be06def27f64ee64ea9f05911de4db0b2aa3446390f6f538e0e8c6', 'webssh/LICENSE-addon-fit': 'e256f01188af527e4d06d21d06fbf785ae9c50d4b328bf03cbe0ba7f0aa4228f', 'webssh/LICENSE-websockets': '3d6a0c050d8bec52fabad502e45fb25bd02bcadbd70dea34d447b6a0ff4e6da8', 'webssh/LICENSE-xterm': 'b569f629d00f2626a8100df2a1798210535621e42164dfd426a6fe5aac7b0ccd', 'webssh/__init__.py': '0a382e04809c591f77c85200eb35e0c7628f20bfc7c69baee15cc6bd1b13fecf', 'webssh/addon-fit.js': 'ba3ea256ce0620a0992a197d6c9baea64823fc93d8da07a9e366ca9943c18527', 'webssh/terminal.css': '061e9028a819557decd0e82b0f32c7cbdb7bf94dc5b38d61dbacff2e3bd6a981', 'webssh/terminal.js': 'fdae920c21d7b1f949a72a145b978bc7fe5e280998b0c2748422b1bc37f90bc4', 'webssh/terminal.py': '0c7adcb0e1e865a445b3390e6e1cf084030f5ec4e69c891dad3b68792b3d79a3', 'webssh/websockets-16.0-py3-none-any.whl': '1637db62fad1dc833276dded54215f2c7fa46912301a24bd94d45d46a011ceec', 'webssh/xterm.css': '854a7c0fb70e8b1a083c16797ab827299fb18744f5ad34f227b48337e33293c6', 'webssh/xterm.js': '14903579ff54664cd72f8e8699e6961a6272c21863ec1c3b118cdc8af5d4a972'}.items():
    ORIGINAL.setdefault(_name,[]).append(_digest)

# Version 1.0.1 is a supported source for the 1.0.2 upgrade.
FILES += ['eagle/archive_notice.py', 'eagle/diagnostics.py', 'eagle/semantic.py', 'eagle/signal_health.py']
for _name,_digest in {'README-EAGLE.md': '8004d57992225e709fb181be24c379997e96710f11d3d66b425d515f0824b8d5', 'VERSION': '145aabe1106cd123b7123194b94bcf8bff4442caf1c5336c3e2c9c671f4895ca', 'bin/LICENSE-mediamtx': 'ecae73b0a23185a35a1222edc0aae5245bb9739420bad0125b0c42e935301a80', 'bin/mediamtx': 'dba1aa55962ef70e9bfbed3d4c51cdb2121a289482461a098df48ee1fdc90acf', 'deploy.py': 'f27cd4e8ecca989838cc7f4b21e6403a5356e3be2831b820d91f1ef1c94a9877', 'eagle-host.py': '09be1dad81a69d5cba7d772afeb8e75147de10736cf1f15c588f52ffc3ad585b', 'eagle/__init__.py': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 'eagle/ai.py': '302e2c90393544e46da0e2318784b594990535374d527f14bd7aaeea0764c0d2', 'eagle/api.py': 'd12925e3940407ab1ae024e4069a355d848ef2d028898e4c0f37b6b11d7ba4ac', 'eagle/app.css': 'd9dee9aa8e83529b85848fe4f1237a11658db3e937d813bcedcbeacd3499b120', 'eagle/app.js': '09d35644ab5f2612e54a1911819bb6ce4a73e2d479897bd40d53d22069aeeae8', 'eagle/backup.py': 'f31abc417bfc5dc87109fbda30ad94c1026777378a60212c8ee0e01fb60eca86', 'eagle/commission.py': 'd3e5c7007422ff750a15a60a97b7da17efb247a726af212516d6d2d6d1a712b8', 'eagle/deferred.py': '245b721d52e6a9c21cfa00675cfb9c6cc622d959869a5e987497933e35a0bc5a', 'eagle/detection_schedule.py': '3edd4bdf4a912e7043ad0a11417b77e142e31210d102efac5611dd8ecabe3d8b', 'eagle/diagnostics.py': 'e4db087ae693e7733d6c8d01b26da7f5efcca14352a5ea9b2d6c1eed6d727744', 'eagle/eagle.svg': '23b84b5bf301a6ae5ea76ad2bf6339a607d98e435502afd0b42d41501256cd01', 'eagle/identities.py': '8b9661b4ba09dcba6b8e5fbf3cd5c3fd3580fbb5eed2486068cc709d05699048', 'eagle/link.py': '4d1625f482142716e884e9d7d04af1f1f2471fec73e0e05a0476e89f054dd493', 'eagle/linux_auth.py': 'f323b9a205aa2bb0ea7aa1c431ea47fb3dc9d68558787d329ff1beb49bf5ac6b', 'eagle/manifest.webmanifest': '164ded3b707d963fe166a4542c867857f08e287d3ad0aa977aa035e6b7f40078', 'eagle/media.py': 'cc56f5e720392e3c607034904aad5af3b45e6af6cb0c4fb97681df093ecd7f91', 'eagle/models/LICENSE': 'f9946796a8a5bd5981565142fa42e3b0cc36aef6f80e86beaf5905b3c0fef1b5', 'eagle/models/coco_labels.txt': 'dc183f003fc753c4c43fae6fdf7f387559449573f13fa32e517fb7453fd380f1', 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess.tflite': '42fb3d70ffb7bb37dd518f730f7be784b831c2078f30c497d0019cc2e987fa26', 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess_edgetpu.tflite': 'b94e2d58222c32f31062c7604e10488e2aba9259ab77462039476a3ba4597fef', 'eagle/nas.py': '0fb5ef5561c697e503f4f8ecf3c237ebd7fc88fff1674423a11976fe913936e7', 'eagle/onvif.py': '98798960e575808d8e7ee5c0de9cb97ca0807a7430fb8175e37a05178b9e2186', 'eagle/recognition.py': 'b5dbd6deb39002efc3c736537dcdbb44b2c6b909057c1e20e56c7ea832bcd9b4', 'eagle/runtime.py': '6d0210fc2fd47fc9639a0ecac130fc18ff016e1db451a4c6c3255ce3ac2507cd', 'eagle/semantic.py': 'a6535cd573d7185228beda87b7cec2fddea3d9ba17cad315adef7b1988ae60b7', 'eagle/session.py': '53955d8febfeba2d4b362d2161a4bd0d906c72b169e0781c54b934bfc643ecd3', 'eagle/state.py': '6fea53897f183effafcfdab2dceea3b32070dfd3f26862528b8fdfc7cf607a11', 'eagle/sw.js': 'b1b42e2db487bd0fca5bef95d89103fc0b482f865dd86300915bf3c71801fc06', 'eagle/transport.py': '4619bcecbbd461e3c09e7073933e497de1e925d2fa3e10024b8ff8f3e006f600', 'eagle/video_decode.py': '672fefb36eac9f6ecad3ff10a3ab19796a9388ed93f7e985cc8f29918c231217', 'eagle/whep.py': 'b4896a982953a3a8c2185c531e3ff72d98441ed0d0109a7bd903c093c41fa986', 'eaglectl.py': 'a91cd76c4031e8acf5193b1d4ff4847c2c58bc537a01ac7c121e68fe54cd178a', 'host/install-login.sh': '06e0ee8026597c46e78742428370fa94325fabbef3a808a2adce305f7c8b2a55', 'host/install.sh': '379a1e8d3c7daf42cd9e769be50e374b8c3a202c93324a5eaddf768a771eaa44', 'host/worker.py': '3bc3d91f49198039a5c7d688389f2b9e4d1c327c1fa8f260e2555671277bb0a7', 'install.sh': '7f2ba6861ac5aa07bdc806277af46a7e926b18dca0d5146492de66fff9b089ee', 'launch.sh': 'ed444ff33dc9ffedb07bf209a504643e9c430e879c2cc9fc41766f8e89a7b1d4', 'restore.sh': '01a6fc14cdbb75f473a6f801ef80f5cef0118c4e017c446b8b2135370d53c69c', 'rtp_publish.py': '586ac1df47fdc70c7456c8374012c3af0be5265ab62363d8a7d3a06960078bb6', 'security_center.py': 'c60795e47a84a7a85357d26526b83fc4141a2c550b2db314fa44463481a71ac3', 'setup-ai.sh': 'aa1f0e4c703a28f1abbf62c208d5b2711c4d4376987cc2b336153a77e261cb51', 'start.sh': 'db5bdc1df01777b659cb47a8389e72bef2c46e468036289ff38a68dd743b04f4', 'system_network.py': 'eba83cd434fa8fface7513612b3328d856583aece8c04f6ea339e9f075d5d448', 'test_411.py': '4600ca5bf457c6468f135dccff6e93244c9720b89f2618eb0ab2500f99a2ce8f', 'test_eagle.py': '81f399f9577ae2b0e81bbd3224cc7b3214cc5067e1b0329605bc4435e792555c', 'test_gateway.py': '7e036c6376c0ecb6d893019d83747ad05b8887c981fe3ee8a5f9057b59a8684e', 'test_release.py': '0c4f57a493bf1481f400db3354c334033c0593cbc87c61e11c2b84db6730cd84', 'universal.py': 'e8fbc1645a2a01075799956af7ed78587403fe3f2df1f7125366cef2807f43b1', 'updates/__init__.py': 'b97b2306f6a9a23c602b09545d095057564df8ffd9b6274bc94749b66f8bc700', 'updates/camera-gateway-updates.service.in': '062fe58342c6e99f7490a5b3d479e9bbbdd34b4d1bcb742840a429c9f3fb163c', 'updates/camera-gateway-updates.socket.in': '7e846270d6189e80b229c7f60444d4421c5411577b7d46de3a9f9c9ba4a9b22c', 'updates/install-service.sh': '46562993f50863e89033261c3d5320510c587cbe703795d19f4168727cc9a799', 'updates/releases.py': '7280d621023199c0ddb5a9022942df914cc7b037488d486653524b3fd26efb63', 'updates/updates.css': '6adf6d03c9a65ae0478fea24f74da93354cbfdfb0617b557281b60773ae27bd4', 'updates/updates.js': 'ef559b5cc76eb01e912fdd50744b211d5835c4e313ce4c45890b3d3cbfdbb2f1', 'updates/worker.py': '63a59eab96dcb9bb64dc824a0f9cc3a02a5020ac3825ff4e3ac4caf4dcea9745', 'upgrade.sh': '39f2ed95099ac9ec4b977a427130d363b062461e44b31704806e51dde0474a23', 'web.html': '30b353f313e1d2d352fac8afdf17535452b3a0f380a262c9c6719235238d3330', 'web.py': '4d8a77d492be06def27f64ee64ea9f05911de4db0b2aa3446390f6f538e0e8c6', 'webssh/LICENSE-addon-fit': 'e256f01188af527e4d06d21d06fbf785ae9c50d4b328bf03cbe0ba7f0aa4228f', 'webssh/LICENSE-websockets': '3d6a0c050d8bec52fabad502e45fb25bd02bcadbd70dea34d447b6a0ff4e6da8', 'webssh/LICENSE-xterm': 'b569f629d00f2626a8100df2a1798210535621e42164dfd426a6fe5aac7b0ccd', 'webssh/__init__.py': '0a382e04809c591f77c85200eb35e0c7628f20bfc7c69baee15cc6bd1b13fecf', 'webssh/addon-fit.js': 'ba3ea256ce0620a0992a197d6c9baea64823fc93d8da07a9e366ca9943c18527', 'webssh/terminal.css': '061e9028a819557decd0e82b0f32c7cbdb7bf94dc5b38d61dbacff2e3bd6a981', 'webssh/terminal.js': 'fdae920c21d7b1f949a72a145b978bc7fe5e280998b0c2748422b1bc37f90bc4', 'webssh/terminal.py': '0c7adcb0e1e865a445b3390e6e1cf084030f5ec4e69c891dad3b68792b3d79a3', 'webssh/websockets-16.0-py3-none-any.whl': '1637db62fad1dc833276dded54215f2c7fa46912301a24bd94d45d46a011ceec', 'webssh/xterm.css': '854a7c0fb70e8b1a083c16797ab827299fb18744f5ad34f227b48337e33293c6', 'webssh/xterm.js': '14903579ff54664cd72f8e8699e6961a6272c21863ec1c3b118cdc8af5d4a972'}.items():
    ORIGINAL.setdefault(_name,[]).append(_digest)

# Version 1.0.2 is a supported source for the 1.0.3 upgrade.
FILES += ['eagle/data_store.py']
for _name,_digest in {'README-EAGLE.md': '8004d57992225e709fb181be24c379997e96710f11d3d66b425d515f0824b8d5', 'VERSION': '9362e356dc70deb5e30e3de8caca220d85d7034be0a1b708b9c9f1981de36135', 'bin/LICENSE-mediamtx': 'ecae73b0a23185a35a1222edc0aae5245bb9739420bad0125b0c42e935301a80', 'bin/mediamtx': 'dba1aa55962ef70e9bfbed3d4c51cdb2121a289482461a098df48ee1fdc90acf', 'deploy.py': '5f6bc6765583e93423e95d011f1f382975c366a4944028951c0dc55b26807490', 'eagle-host.py': '09be1dad81a69d5cba7d772afeb8e75147de10736cf1f15c588f52ffc3ad585b', 'eagle/__init__.py': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 'eagle/ai.py': '8af5acb895b1d7ac890f9e10992d97ba7d399f181faf7551e2f0f6411deed01f', 'eagle/api.py': 'e27f5ef6fae56990e9808cce27e3b2145f213728e408dcd7efc2f7d93e0fbb0f', 'eagle/app.css': 'd9dee9aa8e83529b85848fe4f1237a11658db3e937d813bcedcbeacd3499b120', 'eagle/app.js': '4b5a5ec489a04a0cfb40cdcd417df56754d14e84cc411f8ce9785bc2f7e847ab', 'eagle/archive_notice.py': '30fda0f6fe4d0f39f93f650cd9155ee17926c97bdca61965b53e6f5ab5ec8d24', 'eagle/backup.py': '156c49fb4dc6ae9617f90a0102405e9624ee673755e2b4ecdac509588467cb26', 'eagle/commission.py': 'd3e5c7007422ff750a15a60a97b7da17efb247a726af212516d6d2d6d1a712b8', 'eagle/deferred.py': '4d80ca903c379d5c33d7030b02558615d2b9adc888227e914479e9f397c0bfa5', 'eagle/detection_schedule.py': '0501a9f26d208c4249e0f2ff420c25413371d3fa4ccfab38a98696a557215cd4', 'eagle/diagnostics.py': 'cba040be530220789bb124036e82a76641dd9dc1bc5ab26d16ead9c72720e2d0', 'eagle/eagle.svg': '23b84b5bf301a6ae5ea76ad2bf6339a607d98e435502afd0b42d41501256cd01', 'eagle/identities.py': '8b9661b4ba09dcba6b8e5fbf3cd5c3fd3580fbb5eed2486068cc709d05699048', 'eagle/link.py': '4d1625f482142716e884e9d7d04af1f1f2471fec73e0e05a0476e89f054dd493', 'eagle/linux_auth.py': 'f323b9a205aa2bb0ea7aa1c431ea47fb3dc9d68558787d329ff1beb49bf5ac6b', 'eagle/manifest.webmanifest': '164ded3b707d963fe166a4542c867857f08e287d3ad0aa977aa035e6b7f40078', 'eagle/media.py': '638ca675781549403fcd2881bb351fd14cdded636a30905808c35b67b4a8413c', 'eagle/models/LICENSE': 'f9946796a8a5bd5981565142fa42e3b0cc36aef6f80e86beaf5905b3c0fef1b5', 'eagle/models/coco_labels.txt': 'dc183f003fc753c4c43fae6fdf7f387559449573f13fa32e517fb7453fd380f1', 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess.tflite': '42fb3d70ffb7bb37dd518f730f7be784b831c2078f30c497d0019cc2e987fa26', 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess_edgetpu.tflite': 'b94e2d58222c32f31062c7604e10488e2aba9259ab77462039476a3ba4597fef', 'eagle/nas.py': '0fb5ef5561c697e503f4f8ecf3c237ebd7fc88fff1674423a11976fe913936e7', 'eagle/onvif.py': '98798960e575808d8e7ee5c0de9cb97ca0807a7430fb8175e37a05178b9e2186', 'eagle/recognition.py': 'b5dbd6deb39002efc3c736537dcdbb44b2c6b909057c1e20e56c7ea832bcd9b4', 'eagle/runtime.py': '2cf1c72b3ace76c0e3a8b0fa8fe1820e84b1f94dca77f83f8cffb3af92cf6145', 'eagle/semantic.py': 'b1f5d528ed36bf409585ccbc7a5ff11a34990aa834d27c44cc9d52b6a5864cb5', 'eagle/session.py': '53955d8febfeba2d4b362d2161a4bd0d906c72b169e0781c54b934bfc643ecd3', 'eagle/signal_health.py': '36a8a1432d9223c0c9843bbfdc43d9d4025511b728607abaff4f0c32078c97fb', 'eagle/state.py': 'ebe89aaa56d39c7ae7f269f1501765f9acbe3c2cbb854c28c15b9c6dd2be53da', 'eagle/sw.js': 'b1b42e2db487bd0fca5bef95d89103fc0b482f865dd86300915bf3c71801fc06', 'eagle/transport.py': '4619bcecbbd461e3c09e7073933e497de1e925d2fa3e10024b8ff8f3e006f600', 'eagle/video_decode.py': 'db1f319c5a41df4277a6f0fc268197559b822939ac0bcac9244290a42562826e', 'eagle/whep.py': 'b4896a982953a3a8c2185c531e3ff72d98441ed0d0109a7bd903c093c41fa986', 'eaglectl.py': 'a91cd76c4031e8acf5193b1d4ff4847c2c58bc537a01ac7c121e68fe54cd178a', 'host/install-login.sh': '06e0ee8026597c46e78742428370fa94325fabbef3a808a2adce305f7c8b2a55', 'host/install.sh': '379a1e8d3c7daf42cd9e769be50e374b8c3a202c93324a5eaddf768a771eaa44', 'host/worker.py': '3bc3d91f49198039a5c7d688389f2b9e4d1c327c1fa8f260e2555671277bb0a7', 'install.sh': '7f2ba6861ac5aa07bdc806277af46a7e926b18dca0d5146492de66fff9b089ee', 'launch.sh': 'ed444ff33dc9ffedb07bf209a504643e9c430e879c2cc9fc41766f8e89a7b1d4', 'restore.sh': '01a6fc14cdbb75f473a6f801ef80f5cef0118c4e017c446b8b2135370d53c69c', 'rtp_publish.py': '586ac1df47fdc70c7456c8374012c3af0be5265ab62363d8a7d3a06960078bb6', 'security_center.py': 'c60795e47a84a7a85357d26526b83fc4141a2c550b2db314fa44463481a71ac3', 'setup-ai.sh': 'aa1f0e4c703a28f1abbf62c208d5b2711c4d4376987cc2b336153a77e261cb51', 'start.sh': 'db5bdc1df01777b659cb47a8389e72bef2c46e468036289ff38a68dd743b04f4', 'system_network.py': 'eba83cd434fa8fface7513612b3328d856583aece8c04f6ea339e9f075d5d448', 'test_411.py': '4600ca5bf457c6468f135dccff6e93244c9720b89f2618eb0ab2500f99a2ce8f', 'test_eagle.py': '81f399f9577ae2b0e81bbd3224cc7b3214cc5067e1b0329605bc4435e792555c', 'test_gateway.py': '7e036c6376c0ecb6d893019d83747ad05b8887c981fe3ee8a5f9057b59a8684e', 'test_release.py': '0c4f57a493bf1481f400db3354c334033c0593cbc87c61e11c2b84db6730cd84', 'universal.py': '49c2050f71d5add51ba95d141126b9813e8f8ceae96552d450a845e708808fab', 'updates/__init__.py': 'b97b2306f6a9a23c602b09545d095057564df8ffd9b6274bc94749b66f8bc700', 'updates/camera-gateway-updates.service.in': '062fe58342c6e99f7490a5b3d479e9bbbdd34b4d1bcb742840a429c9f3fb163c', 'updates/camera-gateway-updates.socket.in': '7e846270d6189e80b229c7f60444d4421c5411577b7d46de3a9f9c9ba4a9b22c', 'updates/install-service.sh': '46562993f50863e89033261c3d5320510c587cbe703795d19f4168727cc9a799', 'updates/releases.py': '7280d621023199c0ddb5a9022942df914cc7b037488d486653524b3fd26efb63', 'updates/updates.css': '6adf6d03c9a65ae0478fea24f74da93354cbfdfb0617b557281b60773ae27bd4', 'updates/updates.js': 'ef559b5cc76eb01e912fdd50744b211d5835c4e313ce4c45890b3d3cbfdbb2f1', 'updates/worker.py': '63a59eab96dcb9bb64dc824a0f9cc3a02a5020ac3825ff4e3ac4caf4dcea9745', 'upgrade.sh': '39f2ed95099ac9ec4b977a427130d363b062461e44b31704806e51dde0474a23', 'web.html': '30abf395c9b2a7b0c73f960e4fed74335d4c355e36bff70020115494d41eb203', 'web.py': '400caa6db4516f30fc4cc2a42f4a2896cbca40f18dcb5968f31cc243d128a495', 'webssh/LICENSE-addon-fit': 'e256f01188af527e4d06d21d06fbf785ae9c50d4b328bf03cbe0ba7f0aa4228f', 'webssh/LICENSE-websockets': '3d6a0c050d8bec52fabad502e45fb25bd02bcadbd70dea34d447b6a0ff4e6da8', 'webssh/LICENSE-xterm': 'b569f629d00f2626a8100df2a1798210535621e42164dfd426a6fe5aac7b0ccd', 'webssh/__init__.py': '0a382e04809c591f77c85200eb35e0c7628f20bfc7c69baee15cc6bd1b13fecf', 'webssh/addon-fit.js': 'ba3ea256ce0620a0992a197d6c9baea64823fc93d8da07a9e366ca9943c18527', 'webssh/terminal.css': '061e9028a819557decd0e82b0f32c7cbdb7bf94dc5b38d61dbacff2e3bd6a981', 'webssh/terminal.js': 'fdae920c21d7b1f949a72a145b978bc7fe5e280998b0c2748422b1bc37f90bc4', 'webssh/terminal.py': '0c7adcb0e1e865a445b3390e6e1cf084030f5ec4e69c891dad3b68792b3d79a3', 'webssh/websockets-16.0-py3-none-any.whl': '1637db62fad1dc833276dded54215f2c7fa46912301a24bd94d45d46a011ceec', 'webssh/xterm.css': '854a7c0fb70e8b1a083c16797ab827299fb18744f5ad34f227b48337e33293c6', 'webssh/xterm.js': '14903579ff54664cd72f8e8699e6961a6272c21863ec1c3b118cdc8af5d4a972'}.items():
    ORIGINAL.setdefault(_name,[]).append(_digest)

# Regional, multilingual, and time-sync modules used by the current release.
FILES += [name for name in ('eagle/regional.py','eagle/regional.js','eagle/plate_region.py','eagle/i18n.js','eagle/ntp.py','eagle/trajectory.py','eagle/retention.py','eagle/model_catalog.py','eagle/coral.py','eagle/models/plate-0106.bin','eagle/models/plate-0106.xml') if name not in FILES]

# Verified v1.0.3 source hashes for safe upgrades.
for _name,_digest in {'eagle/transport.py': '4619bcecbbd461e3c09e7073933e497de1e925d2fa3e10024b8ff8f3e006f600', 'eagle/whep.py': 'b4896a982953a3a8c2185c531e3ff72d98441ed0d0109a7bd903c093c41fa986', 'eagle/session.py': '53955d8febfeba2d4b362d2161a4bd0d906c72b169e0781c54b934bfc643ecd3', 'eagle/nas.py': '0fb5ef5561c697e503f4f8ecf3c237ebd7fc88fff1674423a11976fe913936e7', 'host/worker.py': '3bc3d91f49198039a5c7d688389f2b9e4d1c327c1fa8f260e2555671277bb0a7', 'host/install.sh': '379a1e8d3c7daf42cd9e769be50e374b8c3a202c93324a5eaddf768a771eaa44', 'host/install-login.sh': '06e0ee8026597c46e78742428370fa94325fabbef3a808a2adce305f7c8b2a55', 'test_411.py': '4600ca5bf457c6468f135dccff6e93244c9720b89f2618eb0ab2500f99a2ce8f', 'web.py': '400caa6db4516f30fc4cc2a42f4a2896cbca40f18dcb5968f31cc243d128a495', 'system_network.py': 'eba83cd434fa8fface7513612b3328d856583aece8c04f6ea339e9f075d5d448', 'eagle/linux_auth.py': 'f323b9a205aa2bb0ea7aa1c431ea47fb3dc9d68558787d329ff1beb49bf5ac6b', 'eagle-host.py': '09be1dad81a69d5cba7d772afeb8e75147de10736cf1f15c588f52ffc3ad585b', 'test_release.py': '0c4f57a493bf1481f400db3354c334033c0593cbc87c61e11c2b84db6730cd84', 'test_gateway.py': '7e036c6376c0ecb6d893019d83747ad05b8887c981fe3ee8a5f9057b59a8684e', 'web.html': '30abf395c9b2a7b0c73f960e4fed74335d4c355e36bff70020115494d41eb203', 'start.sh': 'db5bdc1df01777b659cb47a8389e72bef2c46e468036289ff38a68dd743b04f4', 'launch.sh': 'ed444ff33dc9ffedb07bf209a504643e9c430e879c2cc9fc41766f8e89a7b1d4', 'security_center.py': 'c60795e47a84a7a85357d26526b83fc4141a2c550b2db314fa44463481a71ac3', 'rtp_publish.py': '586ac1df47fdc70c7456c8374012c3af0be5265ab62363d8a7d3a06960078bb6', 'universal.py': '49c2050f71d5add51ba95d141126b9813e8f8ceae96552d450a845e708808fab', 'deploy.py': 'fe6a025efada16533c4dbb16f71647e8e894452eade5426dc2ac724168c822a8', 'upgrade.sh': '39f2ed95099ac9ec4b977a427130d363b062461e44b31704806e51dde0474a23', 'install.sh': '7f2ba6861ac5aa07bdc806277af46a7e926b18dca0d5146492de66fff9b089ee', 'restore.sh': '01a6fc14cdbb75f473a6f801ef80f5cef0118c4e017c446b8b2135370d53c69c', 'setup-ai.sh': 'aa1f0e4c703a28f1abbf62c208d5b2711c4d4376987cc2b336153a77e261cb51', 'eaglectl.py': '3b4d2ff63a2aefc13a75e0da0ad313b2cc122f9098b13ffc9de2eb6e22888f40', 'bin/mediamtx': 'dba1aa55962ef70e9bfbed3d4c51cdb2121a289482461a098df48ee1fdc90acf', 'bin/LICENSE-mediamtx': 'ecae73b0a23185a35a1222edc0aae5245bb9739420bad0125b0c42e935301a80', 'README-EAGLE.md': '8004d57992225e709fb181be24c379997e96710f11d3d66b425d515f0824b8d5', 'test_eagle.py': '81f399f9577ae2b0e81bbd3224cc7b3214cc5067e1b0329605bc4435e792555c', 'eagle/__init__.py': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 'eagle/ai.py': '8af5acb895b1d7ac890f9e10992d97ba7d399f181faf7551e2f0f6411deed01f', 'eagle/api.py': 'e57c7caaab24e244b79768815b451cf4aa465281d2b080c9c38144ae6eff1e96', 'eagle/app.css': 'd9dee9aa8e83529b85848fe4f1237a11658db3e937d813bcedcbeacd3499b120', 'eagle/app.js': '8472a91ce7ce21eb73d264d8c244f39b5f885521418a089f65450e595a3eb0a0', 'eagle/backup.py': '09f8280da5ce1a2352659d5446b7a993d278a812f58b5b53f763114e1b4e099e', 'eagle/eagle.svg': '23b84b5bf301a6ae5ea76ad2bf6339a607d98e435502afd0b42d41501256cd01', 'eagle/manifest.webmanifest': '164ded3b707d963fe166a4542c867857f08e287d3ad0aa977aa035e6b7f40078', 'eagle/media.py': '638ca675781549403fcd2881bb351fd14cdded636a30905808c35b67b4a8413c', 'eagle/models/LICENSE': 'f9946796a8a5bd5981565142fa42e3b0cc36aef6f80e86beaf5905b3c0fef1b5', 'eagle/models/coco_labels.txt': 'dc183f003fc753c4c43fae6fdf7f387559449573f13fa32e517fb7453fd380f1', 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess.tflite': '42fb3d70ffb7bb37dd518f730f7be784b831c2078f30c497d0019cc2e987fa26', 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess_edgetpu.tflite': 'b94e2d58222c32f31062c7604e10488e2aba9259ab77462039476a3ba4597fef', 'eagle/runtime.py': '2cf1c72b3ace76c0e3a8b0fa8fe1820e84b1f94dca77f83f8cffb3af92cf6145', 'eagle/state.py': 'bedaa6d208f8affdec3c1e0f1ed6fefe1563fde64cb83fede6f872b92f3845ae', 'eagle/sw.js': 'b1b42e2db487bd0fca5bef95d89103fc0b482f865dd86300915bf3c71801fc06', 'updates/__init__.py': 'b97b2306f6a9a23c602b09545d095057564df8ffd9b6274bc94749b66f8bc700', 'updates/releases.py': '7280d621023199c0ddb5a9022942df914cc7b037488d486653524b3fd26efb63', 'VERSION': '49a83c617e37f8a9fb1f3f393f1d17399cf63a911cb43eba0493389f84d02d61', 'updates/camera-gateway-updates.service.in': '062fe58342c6e99f7490a5b3d479e9bbbdd34b4d1bcb742840a429c9f3fb163c', 'updates/camera-gateway-updates.socket.in': '7e846270d6189e80b229c7f60444d4421c5411577b7d46de3a9f9c9ba4a9b22c', 'updates/install-service.sh': '46562993f50863e89033261c3d5320510c587cbe703795d19f4168727cc9a799', 'updates/updates.css': '6adf6d03c9a65ae0478fea24f74da93354cbfdfb0617b557281b60773ae27bd4', 'updates/updates.js': 'ef559b5cc76eb01e912fdd50744b211d5835c4e313ce4c45890b3d3cbfdbb2f1', 'updates/worker.py': '63a59eab96dcb9bb64dc824a0f9cc3a02a5020ac3825ff4e3ac4caf4dcea9745', 'webssh/LICENSE-addon-fit': 'e256f01188af527e4d06d21d06fbf785ae9c50d4b328bf03cbe0ba7f0aa4228f', 'webssh/LICENSE-websockets': '3d6a0c050d8bec52fabad502e45fb25bd02bcadbd70dea34d447b6a0ff4e6da8', 'webssh/LICENSE-xterm': 'b569f629d00f2626a8100df2a1798210535621e42164dfd426a6fe5aac7b0ccd', 'webssh/__init__.py': '0a382e04809c591f77c85200eb35e0c7628f20bfc7c69baee15cc6bd1b13fecf', 'webssh/addon-fit.js': 'ba3ea256ce0620a0992a197d6c9baea64823fc93d8da07a9e366ca9943c18527', 'webssh/terminal.css': '061e9028a819557decd0e82b0f32c7cbdb7bf94dc5b38d61dbacff2e3bd6a981', 'webssh/terminal.js': 'fdae920c21d7b1f949a72a145b978bc7fe5e280998b0c2748422b1bc37f90bc4', 'webssh/terminal.py': '0c7adcb0e1e865a445b3390e6e1cf084030f5ec4e69c891dad3b68792b3d79a3', 'webssh/websockets-16.0-py3-none-any.whl': '1637db62fad1dc833276dded54215f2c7fa46912301a24bd94d45d46a011ceec', 'webssh/xterm.css': '854a7c0fb70e8b1a083c16797ab827299fb18744f5ad34f227b48337e33293c6', 'webssh/xterm.js': '14903579ff54664cd72f8e8699e6961a6272c21863ec1c3b118cdc8af5d4a972', 'eagle/onvif.py': '98798960e575808d8e7ee5c0de9cb97ca0807a7430fb8175e37a05178b9e2186', 'eagle/link.py': '4d1625f482142716e884e9d7d04af1f1f2471fec73e0e05a0476e89f054dd493', 'eagle/commission.py': 'd3e5c7007422ff750a15a60a97b7da17efb247a726af212516d6d2d6d1a712b8', 'eagle/deferred.py': 'a7be6fe47c8eb6d790e53db84a06b6fa3365eef953b5370f36cd482e984b63f1', 'eagle/detection_schedule.py': '0501a9f26d208c4249e0f2ff420c25413371d3fa4ccfab38a98696a557215cd4', 'eagle/video_decode.py': 'db1f319c5a41df4277a6f0fc268197559b822939ac0bcac9244290a42562826e', 'eagle/recognition.py': 'b5dbd6deb39002efc3c736537dcdbb44b2c6b909057c1e20e56c7ea832bcd9b4', 'eagle/identities.py': '12faf0101d97f6ba999624e9f84a684f159b1f735efda9f8a9dbf995d951d3ee', 'eagle/archive_notice.py': '30fda0f6fe4d0f39f93f650cd9155ee17926c97bdca61965b53e6f5ab5ec8d24', 'eagle/diagnostics.py': '3e4ea235155a13204216ede30fe186a8b0087e58bb1aad19ab4c12ada4bd5faa', 'eagle/semantic.py': 'b1f5d528ed36bf409585ccbc7a5ff11a34990aa834d27c44cc9d52b6a5864cb5', 'eagle/signal_health.py': '36a8a1432d9223c0c9843bbfdc43d9d4025511b728607abaff4f0c32078c97fb', 'eagle/data_store.py': '9eb09350d92ec45e61161d6811f8ff1735e454699d0125653da107fa322ca8b2', 'eagle/retention.py': '2c3d1e6183e115f1e2ba7fdbd4ca27208cab3c93ef9a15620e01b2fe7ed45f35', 'eagle/model_catalog.py': 'f99048c0dbaa37c332f3ac4ca0c1a6a360aad62e2732b964e30f6badf20fcf65', 'eagle/coral.py': '156370dd37f83276328b11cfa8051c24d1b756112a9559cd8de4b547f066f0d5', 'eagle/models/plate-0106.bin': '7f96bfaa0ac3af65d136f6a185d1d78d68d03bab2e1f2faafe1d27ccd94b0dc1', 'eagle/models/plate-0106.xml': '69ed174cee70e19b098215f53d1fe6f27edc5b417790bbc44cde7f37cc082fae'}.items():
    ORIGINAL.setdefault(_name,[]).append(_digest)

def ensure_tls(dest):
    folder=dest/'tls'
    folder.mkdir(exist_ok=True,mode=0o700)
    cert,key=folder/'server.crt',folder/'server.key'
    if not cert.exists() and not key.exists():
        names={'localhost', socket.gethostname(), socket.getfqdn()}
        san=['DNS:'+name for name in sorted(names) if re.fullmatch(r'[a-zA-Z0-9.-]+',name)]
        addresses=[]
        with contextlib.suppress(OSError,subprocess.SubprocessError):
            addresses=subprocess.check_output(['/bin/hostname','-I'],text=True,stderr=subprocess.DEVNULL,timeout=3).split()
        for ip in addresses:
            with contextlib.suppress(ValueError):
                san.append('IP:'+str(ipaddress.ip_address(ip)))
        with tempfile.TemporaryDirectory(dir=folder) as d:
            subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:3072','-sha256',
                '-days','365','-nodes','-subj','/CN=Eagle AI NVR','-addext','subjectAltName='+','.join(san),
                '-keyout',d+'/key','-out',d+'/cert'],check=True,stderr=subprocess.DEVNULL)
            os.rename(d+'/key',key)
            os.rename(d+'/cert',cert)
        print('Created a local self-signed certificate. Verify its fingerprint out of band.')
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert,key)
    subprocess.run(['/usr/bin/openssl','x509','-noout','-sha256','-fingerprint','-in',str(cert)],check=True)


def running(dest,kind):
    try:
        pid=int((dest/(kind+'.pid')).read_text().strip())
        if pid<=1:return
        proc=Path('/proc')/str(pid)
        if proc.stat().st_uid!=os.getuid() or (proc/'cwd').resolve()!=dest:return
        args=(proc/'cmdline').read_bytes().decode().strip('\0').split('\0')
        exe=(proc/'exe').resolve(strict=True)
        python=bool(re.fullmatch(r'python3(?:\.\d+)?',exe.name))
        if kind=='web':
            if not python or (dest/args[-1]).resolve()!=dest/'web.py':return
        elif not ((python and args[-2:]==['eaglectl.py','run']) or
                  (exe==dest/'bin/mediamtx' and (dest/args[-1]).resolve()==dest/'mediamtx.yml')):return
        env=dict(x.split('=',1) for x in (proc/'environ').read_text().split('\0') if '=' in x)
        return pid,env
    except (ValueError,OSError):
        return


def stop(dest,kind,old):
    import select
    fd=os.pidfd_open(old[0])
    try:
        if running(dest,kind)!=old:raise RuntimeError(kind+' process changed. No signal sent.')
        signal.pidfd_send_signal(fd,signal.SIGINT if kind=='gateway' else signal.SIGTERM)
        if not select.select([fd],[],[],25)[0]:raise RuntimeError('Timeout stopping '+kind)
    finally:os.close(fd)


def start(dest,kind,env):
    cmd=['/usr/bin/python3','-u','web.py'] if kind=='web' else ['./start.sh']
    with (dest/(kind+'.log')).open('ab') as log:
        p=subprocess.Popen(cmd,cwd=dest,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    (dest/(kind+'.pid')).write_text(str(p.pid)+'\n')
    return p


def healthy(dest,kind,env,p):
    import json
    port=int(env.get('WEB_HTTPS_PORT','8443')) if kind=='web' else (8554 if env.get('EAGLE_MEDIA_MODE')=='unified' else 18554)
    host=env.get('WEB_BIND','0.0.0.0') if kind=='web' else '127.0.0.1'
    if host=='0.0.0.0':host='127.0.0.1'
    for _ in range(75):
        time.sleep(.25)
        if p.poll() is not None:break
        try:
            with socket.create_connection((host,port),timeout=.5) as s:
                if kind=='web':
                    with ssl._create_unverified_context().wrap_socket(s,server_hostname=host) as tls:
                        tls.settimeout(2)
                        tls.sendall(b'GET /manifest.webmanifest HTTP/1.0\r\nHost: localhost\r\n\r\n')
                        if b' 200 ' not in tls.recv(1024):continue
                else:
                    status=json.loads((dest/'eagle-status.json').read_bytes())
                    cfg=json.loads((dest/'eagle.json').read_bytes()) if (dest/'eagle.json').exists() else {}
                    if not status.get('ingest') or time.time()-status.get('at',0)>4:continue
                    if cfg.get('rtsp',True) and not status.get('public'):continue
            print(kind,'ready, port',port,flush=True)
            return
        except (OSError,ValueError):pass
    raise RuntimeError('Startup failed. Check '+kind+'.log')


def main(dest,uid,mode):
    data={name:(BASE/name).read_bytes() for name in FILES}
    if os.getuid()==0:
        account=pwd.getpwuid(uid)
        os.initgroups(account.pw_name,account.pw_gid)
        os.setgid(account.pw_gid)
        os.setuid(uid)
        os.environ.update(HOME=account.pw_dir,USER=account.pw_name)
    if os.getuid()!=uid or not uid:raise SystemExit('Use the unprivileged VMS owner.')
    os.umask(0o077)
    os.chdir(dest)
    if not all((dest/n).is_file() for n in ('cameras.json','credentials.py','bridge.py','system_network.py','mediamtx.yml')):
        raise SystemExit('Incomplete gateway directory.')
    if not os.access(dest,os.W_OK):raise SystemExit('VMS owner cannot write here.')
    if sys.version_info<(3,10):raise SystemExit('Python 3.10+ required.')
    try:import cryptography,yaml
    except ImportError:raise SystemExit('Install python3-cryptography and python3-yaml first.')
    if os.uname().machine!='x86_64':raise SystemExit('The included media server requires Linux x86_64.')
    cfg=yaml.safe_load((dest/'mediamtx.yml').read_text())
    if (not isinstance(cfg,dict) or cfg.get('authMethod','internal')!='internal' or
        cfg.get('rtspEncryption','no') not in ('no',False) or not str(cfg.get('rtspAddress',':8554')).endswith(':8554') or
        not any(p.get('action')=='read' for u in cfg.get('authInternalUsers',[]) for p in u.get('permissions',[]))):
        raise SystemExit('Review the existing RTSP listener and permitted readers before upgrading.')
    for name,content in data.items():
        path=dest/name
        if path.is_symlink() or path.parent.resolve()!=path.parent:raise SystemExit('Refusing symlink: '+name)
        if name.endswith('.py'):compile(content,name,'exec')
        if path.exists() and path.read_bytes()!=content and hashlib.sha256(path.read_bytes()).hexdigest() not in ORIGINAL.get(name,[]):
            raise SystemExit('Local changes in '+name+'. No overwrite. Merge before continuing.')
    if any((dest/n).is_symlink() for n in ('tls','tls/server.key','tls/server.crt','gateway.pid','web.pid','web.log','gateway.log')):
        raise SystemExit('Check existing TLS, PID or log symlinks.')
    cert,key=dest/'tls/server.crt',dest/'tls/server.key'
    if cert.exists()!=key.exists():raise SystemExit('Incomplete TLS certificate/key pair.')
    if cert.exists():ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert,key)
    if mode=='check':
        print('Compatible installation:',dest)
        return
    current={k:running(dest,k) for k in ('web','gateway')} if mode=='full' else {}
    if current and not all(current.values()):
        raise SystemExit('Could not verify both launcher processes. Use --files-only for stopped or supervised installations.')
    ensure_tls(dest)
    backup=Path(tempfile.mkdtemp(prefix='.before-eagle-',dir=dest))
    print('Backup:',backup,flush=True)
    changed=[];stopped=[];started={}
    try:
        for kind,old in current.items():
            stop(dest,kind,old)
            stopped.append(kind)
        for name,content in data.items():
            target=dest/name
            if target.exists() and target.read_bytes()==content:continue
            target.parent.mkdir(exist_ok=True,mode=0o750,parents=True)
            if target.is_file():
                (backup/name).parent.mkdir(exist_ok=True,parents=True)
                shutil.copy2(target,backup/name)
            with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as f:
                f.write(content)
                os.fchmod(f.fileno(),0o750 if name.endswith('.sh') or name in ('web.py','eaglectl.py','bin/mediamtx') else 0o640)
            os.replace(f.name,target)
            changed.append(name)
        for kind in reversed(stopped):
            env=current[kind][1]
            started[kind]=start(dest,kind,env)
            healthy(dest,kind,env,started[kind])
    except BaseException:
        for kind,p in started.items():
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=25)
        for name in reversed(changed):
            if (backup/name).is_file():shutil.copy2(backup/name,dest/name)
            else:(dest/name).unlink()
        for kind in reversed(stopped):start(dest,kind,current[kind][1])
        print('Rolled back application files. Verify service status.',flush=True)
        raise
    if mode=='files':print('Files updated. Start both components with your supervisor or ./launch.sh.')
    else:print('Eagle AI NVR ready.')


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(),int(sys.argv[2]),sys.argv[3])
