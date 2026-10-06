'use strict';

const os = require('node:os');
const originalNetworkInterfaces = os.networkInterfaces.bind(os);

const isKnownSandboxFailure = (error) => {
  const text = String(error && (error.stack || error.message || error)).toLowerCase();
  return text.includes('uv_interface_addresses') ||
    (text.includes('networkinterfaces') &&
      (text.includes('operation not permitted') || text.includes('unknown system error')));
};

os.networkInterfaces = function networkInterfacesCompat() {
  try {
    return originalNetworkInterfaces();
  } catch (error) {
    if (!isKnownSandboxFailure(error)) throw error;
    return {
      lo: [
        {
          address: '127.0.0.1',
          netmask: '255.0.0.0',
          family: 'IPv4',
          mac: '00:00:00:00:00:00',
          internal: true,
          cidr: '127.0.0.1/8',
        },
        {
          address: '::1',
          netmask: 'ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff',
          family: 'IPv6',
          mac: '00:00:00:00:00:00',
          internal: true,
          cidr: '::1/128',
          scopeid: 0,
        },
      ],
    };
  }
};
