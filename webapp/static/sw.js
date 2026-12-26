// Runs in the background on the phone so notifications arrive while the app is closed.
// It doesn't store pages: the app needs your computer anyway.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data.json(); } catch { /* still show something: phones drop apps that stay silent */ }
  e.waitUntil(self.registration.showNotification(d.title || 'Price watch', {
    body: d.body || 'Open the app to see what happened.', tag: d.tag, icon: '/static/icons/icon-192.png',
  }));
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  e.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (open.length) return open[0].focus();
    return self.clients.openWindow('/');
  })());
});
