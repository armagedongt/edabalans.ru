(function () {
  'use strict';

  let target = JSON.parse(document.getElementById('destination').textContent);
  const status = document.getElementById('status');
  const button = document.getElementById('open-post');
  const app = window.Telegram && window.Telegram.WebApp;
  let navigationRequested = false;
  let verified = false;
  button.href = target;

  function record(event, granted) {
    fetch('/apps/channel-bridge/event', {
      method: 'POST', credentials: 'omit', cache: 'no-store', keepalive: true,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ init_data: app.initData, event, granted: granted == null ? null : granted })
    }).catch(function () { /* Analytics never delay opening the channel. */ });
  }

  function continueToChannel(requestWriteAccess) {
    if (navigationRequested) return;
    if (requestWriteAccess === true &&
        typeof app.requestWriteAccess === 'function' && app.isVersionAtLeast('6.9')) {
      try {
        record('channel_permission_requested');
        app.requestWriteAccess(function (granted) {
          record('channel_permission_result', granted);
          if (!navigationRequested) openPost();
        });
      } catch (_) {
        record('channel_permission_unavailable');
        openPost();
      }
    } else {
      if (requestWriteAccess === true) record('channel_permission_unavailable');
      openPost();
    }
  }

  function openPost() {
    if (typeof app.openTelegramLink !== 'function') return;
    try {
      // Android guards SDK link commands without a recent in-app tap. Its
      // WebView handles ordinary t.me navigation through the native client.
      if (app.platform === 'android' || app.platform === 'android_x') {
        window.location.replace(target);
      } else {
        app.openTelegramLink(target);
      }
    } catch (error) {
      window.EdabalansBrowserErrors?.report('bridge-open', error, {surface: 'channel-bridge'});
      status.textContent = 'Если канал не открылся, нажмите «Открыть канал».';
      return;
    }
    navigationRequested = true;
    record('channel_open_requested');
    // Desktop was verified by the owner. On mobile, let Telegram finish the
    // navigation; an immediate close can discard it or hide the fallback card.
    if (app.platform === 'tdesktop' || app.platform === 'macos') {
      try { app.close(); } catch (_) { /* Keep the channel link usable. */ }
    }
  }

  if (!app || !app.initData) {
    return;
  }
  button.addEventListener('click', function () {
    // Let the link navigate even if the Telegram SDK silently ignores a command.
    navigationRequested = true;
    if (verified) record('channel_open_requested');
  });
  app.ready();

  async function verify(timeout) {
    const controller = new AbortController();
    const timer = setTimeout(function () { controller.abort(); }, timeout);
    try {
      const response = await fetch('/apps/channel-bridge/verify', {
        method: 'POST',
        credentials: 'omit',
        cache: 'no-store',
        referrerPolicy: 'no-referrer',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ init_data: app.initData }),
        signal: controller.signal
      });
      if (!response.ok) throw Object.assign(new Error('Verification unavailable'), {status: response.status});
      return await response.json();
    } catch (error) {
      if (!controller.signal.aborted) throw error;
      throw Object.assign(new Error('Bridge verification timed out'), {status: 504});
    } finally {
      clearTimeout(timer);
    }
  }

  verify(3000).catch(function (error) {
    // The server reuses the first verified visit for the same signed launch.
    if (error.status !== 504 || navigationRequested) throw error;
    return verify(6000);
  }).then(function (data) {
    if (navigationRequested) return;
    if (typeof data.destination !== 'string' || !/^https:\/\/t\.me\/Fitness_Talks\/[1-9][0-9]*$/.test(data.destination)) throw new Error('Unexpected destination');
    verified = true;
    target = data.destination;
    button.href = target;
    const user = app.initDataUnsafe && app.initDataUnsafe.user;
    const alreadyAllowed = user && user.allows_write_to_pm === true;
    continueToChannel(data.request_write_access === true && !alreadyAllowed);
  }).catch(function (error) {
    if (!navigationRequested) {
      window.EdabalansBrowserErrors?.report('bridge-open', error, {surface: 'channel-bridge'});
      status.textContent = 'Если канал не открылся, нажмите «Открыть канал».';
    }
  });
}());
