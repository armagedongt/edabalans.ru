(function () {
  'use strict';

  if (window.EdabalansContentGallery) return;

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (char) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char];
    });
  }

  function imageData(item, index) {
    return typeof item === 'string'
      ? {src: item, alt: ''}
      : {src: String(item && item.src || ''), alt: String(item && item.alt || '')};
  }

  function markup(items) {
    var images = (items || []).map(imageData).filter(function (item) { return item.src; });
    if (!images.length) return '';
    return '<section class="eb-content-gallery" data-eb-content-gallery>' +
      '<div class="eb-content-gallery__wrap">' +
      (images.length > 1 ? '<button class="eb-content-gallery__slider-previous" type="button" aria-label="Назад">‹</button>' : '') +
      '<div class="eb-content-gallery__slider"><div class="eb-content-gallery__track">' +
      images.map(function (item) {
        return '<img src="' + escapeHtml(item.src) + '" alt="' + escapeHtml(item.alt) + '" loading="lazy" decoding="async">';
      }).join('') +
      '</div></div>' +
      (images.length > 1 ? '<button class="eb-content-gallery__slider-next" type="button" aria-label="Вперёд">›</button>' : '') +
      '</div><div class="eb-content-gallery__counter">Листайте → 1 / ' + images.length + '</div>' +
      '<div class="eb-content-gallery__lightbox" aria-hidden="true"><button class="eb-content-gallery__lightbox-close" type="button" aria-label="Закрыть">×</button><button class="eb-content-gallery__lightbox-previous" type="button" aria-label="Назад">‹</button><img class="eb-content-gallery__lightbox-image" src="" alt="" loading="eager" decoding="async"><button class="eb-content-gallery__lightbox-next" type="button" aria-label="Вперёд">›</button></div></section>';
  }

  function bind(root) {
    (root || document).querySelectorAll('[data-eb-content-gallery]').forEach(function (gallery) {
      if (gallery.dataset.ebContentGalleryBound) return;
      gallery.dataset.ebContentGalleryBound = 'true';
      var slider = gallery.querySelector('.eb-content-gallery__slider');
      var images = Array.from(gallery.querySelectorAll('.eb-content-gallery__track img'));
      var counter = gallery.querySelector('.eb-content-gallery__counter');
      var sliderPrevious = gallery.querySelector('.eb-content-gallery__slider-previous');
      var sliderNext = gallery.querySelector('.eb-content-gallery__slider-next');
      var lightbox = gallery.querySelector('.eb-content-gallery__lightbox');
      var lightboxImage = gallery.querySelector('.eb-content-gallery__lightbox-image');
      var close = gallery.querySelector('.eb-content-gallery__lightbox-close');
      var previous = gallery.querySelector('.eb-content-gallery__lightbox-previous');
      var next = gallery.querySelector('.eb-content-gallery__lightbox-next');
      var preset = gallery.hasAttribute('data-layout');
      var opener;
      var index = 0;
      var sliderIndex = 0;
      var touchStartX = 0;

      function updateSliderState() {
        var sliderRect = slider.getBoundingClientRect();
        var closestIndex = 0;
        var closestDistance = Infinity;
        images.forEach(function (image, imageIndex) {
          var rect = image.getBoundingClientRect();
          var distance = Math.abs(rect.left - sliderRect.left);
          if (distance < closestDistance) {
            closestDistance = distance;
            closestIndex = imageIndex;
          }
        });
        if (preset && slider.scrollWidth - slider.clientWidth - slider.scrollLeft < 1) {
          if (sliderNext) sliderNext.disabled = true;
          if (sliderPrevious) sliderPrevious.disabled = slider.scrollLeft < 1;
          counter.textContent = images.length + ' / ' + images.length;
          sliderIndex = images.findIndex(function (image) { return image.getBoundingClientRect().left >= sliderRect.left - 1; });
          return;
        }
        sliderIndex = closestIndex;
        counter.textContent = 'Листайте → ' + (sliderIndex + 1) + ' / ' + images.length;
        if (sliderPrevious) sliderPrevious.disabled = sliderIndex === 0;
        if (sliderNext) sliderNext.disabled = sliderIndex === images.length - 1;
      }

      function scrollToImage(imageIndex) {
        if (imageIndex < 0 || imageIndex >= images.length) return;
        var sliderRect = slider.getBoundingClientRect();
        var imageRect = images[imageIndex].getBoundingClientRect();
        slider.scrollTo({
          left: slider.scrollLeft + (imageRect.left - sliderRect.left),
          behavior: preset && window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'
        });
      }

      function updateLightbox() {
        lightboxImage.src = images[index].src;
        lightboxImage.alt = images[index].alt;
        previous.disabled = index === 0;
        next.disabled = index === images.length - 1;
      }

      function closeLightbox() {
        lightbox.classList.remove('active');
        lightbox.setAttribute('aria-hidden', 'true');
        document.body.style.overflow = '';
        if (opener) opener.focus({preventScroll: true});
      }

      slider.addEventListener('scroll', updateSliderState, {passive: true});
      if (sliderPrevious) sliderPrevious.onclick = function () { scrollToImage(sliderIndex - 1); };
      if (sliderNext) sliderNext.onclick = function () { scrollToImage(sliderIndex + 1); };
      updateSliderState();

      images.forEach(function (image, imageIndex) {
        if (preset) {
          image.tabIndex = 0;
          image.setAttribute('role', 'button');
          image.onkeydown = function (event) {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault();
              image.click();
            }
          };
        }
        image.onclick = function () {
          index = imageIndex;
          updateLightbox();
          lightbox.classList.add('active');
          lightbox.setAttribute('aria-hidden', 'false');
          document.body.style.overflow = 'hidden';
          if (preset) {
            opener = image;
            close.focus({preventScroll: true});
          }
        };
      });
      previous.onclick = function (event) {
        event.stopPropagation();
        if (index > 0) {
          index -= 1;
          updateLightbox();
          if (preset && previous.disabled) close.focus();
        }
      };
      next.onclick = function (event) {
        event.stopPropagation();
        if (index < images.length - 1) {
          index += 1;
          updateLightbox();
          if (preset && next.disabled) close.focus();
        }
      };
      close.onclick = function (event) {
        event.stopPropagation();
        closeLightbox();
      };
      lightbox.onclick = function (event) {
        if (event.target === lightbox) closeLightbox();
      };
      lightbox.addEventListener('touchstart', function (event) {
        if (event.touches.length === 1) touchStartX = event.touches[0].clientX;
      }, {passive: true});
      lightbox.addEventListener('touchend', function (event) {
        if (event.changedTouches.length !== 1) return;
        var difference = event.changedTouches[0].clientX - touchStartX;
        if (Math.abs(difference) < 50) return;
        if (difference < 0 && index < images.length - 1) {
          index += 1;
          updateLightbox();
        }
        if (difference > 0 && index > 0) {
          index -= 1;
          updateLightbox();
        }
      }, {passive: true});
      // A replaceable preview must not leave a document listener retaining old pictures.
      (preset ? gallery : document).addEventListener('keydown', function (event) {
        if (!lightbox.classList.contains('active')) return;
        if (preset && event.key === 'Tab') {
          var buttons = [close, previous, next].filter(function (button) {
            return !button.disabled && button.offsetWidth;
          });
          event.preventDefault();
          buttons[(buttons.indexOf(document.activeElement) + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length].focus();
        }
        if (event.key === 'ArrowRight' && index < images.length - 1) {
          index += 1;
          updateLightbox();
        }
        if (event.key === 'ArrowLeft' && index > 0) {
          index -= 1;
          updateLightbox();
        }
        if (event.key === 'Escape') closeLightbox();
        else if (preset && document.activeElement.disabled) close.focus();
      });
    });
  }

  function addStyles() {
    if (document.getElementById('eb-content-gallery-styles')) return;
    var style = document.createElement('style');
    style.id = 'eb-content-gallery-styles';
    style.textContent = '.eb-content-gallery__wrap{position:relative}.eb-content-gallery__slider{margin:16px 0 8px;overflow-x:auto;scroll-snap-type:x mandatory;-webkit-overflow-scrolling:touch;scrollbar-width:none;scroll-behavior:smooth}.eb-content-gallery__slider::-webkit-scrollbar{display:none}.eb-content-gallery__track{display:flex;gap:10px;padding:0 16px}.eb-content-gallery__track img{flex:0 0 85%;width:85%;height:auto;border-radius:12px;scroll-snap-align:start;display:block;cursor:zoom-in}.eb-content-gallery__counter{text-align:center;font-size:16px;line-height:1;opacity:.65;margin-bottom:16px}.eb-content-gallery__slider-previous,.eb-content-gallery__slider-next{position:absolute;top:50%;transform:translateY(-50%);z-index:3;width:46px;height:64px;border:0;border-radius:10px;background:rgba(0,0,0,.45);color:#fff;font-size:42px;cursor:pointer}.eb-content-gallery__slider-previous{left:18px}.eb-content-gallery__slider-next{right:18px}.eb-content-gallery__slider-previous:disabled,.eb-content-gallery__slider-next:disabled{opacity:0;pointer-events:none}.eb-content-gallery__lightbox{position:fixed;inset:0;z-index:999999;display:none;align-items:center;justify-content:center;background:rgba(0,0,0,.94);padding:15px;overflow:auto}.eb-content-gallery__lightbox.active{display:flex}.eb-content-gallery__lightbox-image{max-width:95vw;max-height:95vh;width:auto;height:auto;object-fit:contain;display:block}.eb-content-gallery__lightbox-close,.eb-content-gallery__lightbox-previous,.eb-content-gallery__lightbox-next{position:absolute;z-index:2;border:0;background:rgba(0,0,0,.35);color:#fff;cursor:pointer}.eb-content-gallery__lightbox-close{top:15px;right:15px;width:44px;height:44px;border-radius:50%;font-size:30px}.eb-content-gallery__lightbox-previous,.eb-content-gallery__lightbox-next{top:50%;transform:translateY(-50%);width:50px;height:70px;font-size:50px;border-radius:10px}.eb-content-gallery__lightbox-previous{left:10px}.eb-content-gallery__lightbox-next{right:10px}.eb-content-gallery__lightbox-previous:disabled,.eb-content-gallery__lightbox-next:disabled{opacity:0;pointer-events:none}@media(max-width:767px){.eb-content-gallery__slider-previous,.eb-content-gallery__slider-next,.eb-content-gallery__lightbox-previous,.eb-content-gallery__lightbox-next{display:none}}@media(min-width:768px){.eb-content-gallery__track img{flex:0 0 auto;width:auto;max-height:90vh;max-width:85vw;object-fit:contain}}';
    style.textContent += `
      .eb-content-gallery[data-layout]{--ratio:4/3;--size:min(61%,270px);margin:0;padding:0;border:0;background:transparent}
      .eb-content-gallery[data-layout="stories"]{--ratio:9/16}
      .eb-content-gallery[data-layout="square"]{--ratio:1;--size:min(68%,370px)}
      .eb-content-gallery[data-layout="wide"]{--ratio:16/9;--size:88%}
      .eb-content-gallery[data-layout="grid-2"]{--cols:2}
      .eb-content-gallery[data-layout="grid-3"]{--cols:3}
      .eb-content-gallery[data-layout="grid-4"]{--cols:4}
      .eb-content-gallery[data-layout] .eb-content-gallery__track{gap:12px;padding:0}
      .eb-content-gallery[data-layout] .eb-content-gallery__track img{object-fit:cover;min-width:0;width:100%;aspect-ratio:var(--ratio);height:auto;max-height:none;max-width:none;flex:0 0 var(--size);border-radius:16px}
      .eb-content-gallery[data-layout] .eb-content-gallery__track img:focus-visible{outline:3px solid #0876b2;outline-offset:-3px}
      .eb-content-gallery[data-layout^="grid-"] .eb-content-gallery__track{display:grid;grid-template-columns:repeat(var(--cols),minmax(0,1fr))}
      .eb-content-gallery[data-layout^="grid-"] .eb-content-gallery__slider{overflow:visible}
      .eb-content-gallery[data-layout^="grid-"] :is(.eb-content-gallery__slider-previous,.eb-content-gallery__slider-next,.eb-content-gallery__counter),
      .eb-content-gallery[data-layout] .eb-content-gallery__wrap:not(:has(button)) + .eb-content-gallery__counter{display:none}
      .eb-content-gallery[data-layout] :is(.eb-content-gallery__slider-previous,.eb-content-gallery__slider-next){height:44px;width:44px;border-radius:50%;background:#fff;color:#0c71a9;line-height:36px;font-size:34px;box-shadow:0 4px 16px #0c395031}
      @media(max-width:600px){.eb-content-gallery[data-layout] .eb-content-gallery__track{gap:6px}.eb-content-gallery[data-layout] .eb-content-gallery__track img{border-radius:9px}}
      @media(prefers-reduced-motion:reduce){.eb-content-gallery[data-layout] .eb-content-gallery__slider{scroll-behavior:auto}}
    `;
    document.head.appendChild(style);
  }

  function mount(root, items, layout) {
    if (!['grid-2', 'grid-3', 'grid-4', 'stories', 'square', 'wide'].includes(layout)) {
      throw new Error('Unknown gallery layout');
    }
    root.innerHTML = markup(items);
    if (!root.firstElementChild) return;
    root.firstElementChild.dataset.layout = layout;
    bind(root);
  }

  addStyles();
  window.EdabalansContentGallery = {markup: markup, bind: bind, mount: mount};
}());
