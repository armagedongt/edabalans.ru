(() => {
  const frameSelector = 'iframe[data-media-player]';
  let activeFrame = null;

  const frames = () => [...document.querySelectorAll(frameSelector)];
  const localMedia = () => [...document.querySelectorAll('audio,video')];
  const frameOrigin = (frame) => {
    const source = frame.getAttribute('data-media-src')
      || frame.getAttribute('data-disabled-media-src')
      || frame.getAttribute('src');
    try { return new URL(source, location.href).origin; } catch (_error) { return location.origin; }
  };
  const pauseFrame = (frame) => {
    frame.contentWindow?.postMessage({ type: 'edabalans:pause-player' }, frameOrigin(frame));
  };
  const pauseLocalMedia = (except = null) => {
    localMedia().forEach((media) => {
      if (media !== except && !media.paused) media.pause();
    });
  };
  const pauseOtherFrames = (except = null) => {
    frames().forEach((frame) => {
      if (frame !== except) pauseFrame(frame);
    });
  };

  const claimLocalSound = (event) => {
    const media = event.target;
    if (!(media instanceof HTMLMediaElement)) return;
    // Muted decorative loops must not interrupt the primary VSL autoplay.
    if (media.paused || media.muted || media.volume === 0) return;
    activeFrame = null;
    pauseLocalMedia(media);
    pauseOtherFrames();
  };
  document.addEventListener('play', claimLocalSound, true);
  document.addEventListener('volumechange', claimLocalSound, true);

  window.addEventListener('message', (event) => {
    const frame = frames().find((candidate) => event.source === candidate.contentWindow) || null;
    if (!frame || event.origin !== frameOrigin(frame)) return;
    if (event.data?.type === 'edabalans:player-idle') {
      if (activeFrame === frame) activeFrame = null;
      return;
    }
    if (!['edabalans:player-starting','edabalans:player-active'].includes(event.data?.type)) return;
    activeFrame = frame;
    pauseLocalMedia();
    pauseOtherFrames(frame);
  });

  document.addEventListener('load', (event) => {
    const frame = event.target;
    if (!(frame instanceof HTMLIFrameElement) || !frame.matches(frameSelector)) return;
    const audibleLocalMedia = localMedia().some((media) => !media.paused && !media.muted && media.volume > 0);
    if (audibleLocalMedia) {
      pauseFrame(frame);
      return;
    }
    // A lazy-loaded review is silent until its player claims audio focus.
    if (frame.dataset.mediaContext === 'anya-review') return;
    if (activeFrame && activeFrame !== frame) pauseFrame(frame);
  }, true);

  window.EdaMediaCoordinator = Object.freeze({
    pauseAll() {
      activeFrame = null;
      pauseLocalMedia();
      pauseOtherFrames();
    }
  });
})();
