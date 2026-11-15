// Work page: an exhibition of one work. The page scrolls freely; a counter follows along,
// arrow keys move between photos, and clicking opens the photo full screen (image only).
import './protect.js';
import { fadeImages, reveal, reducedMotion } from './motion.js';
import PhotoSwipeLightbox from '../vendor/photoswipe/photoswipe-lightbox.esm.min.js';

fadeImages();
reveal(document.querySelectorAll('.reveal'));

const gallery = document.getElementById('gallery');
if (gallery) {
  const lightbox = new PhotoSwipeLightbox({
    gallery,
    children: 'a.plate__link',
    pswpModule: () => import('../vendor/photoswipe/photoswipe.esm.min.js'),
    bgOpacity: 1,
    showHideAnimationType: reducedMotion ? 'none' : 'zoom',
    showAnimationDuration: 350,
    hideAnimationDuration: 300,
    paddingFn: (viewport) => (viewport.x < 700 ? { top: 0, bottom: 0, left: 0, right: 0 } : { top: 40, bottom: 40, left: 40, right: 40 }),
  });
  lightbox.init();
}

const plates = [...document.querySelectorAll('.plate')];
if (plates.length > 1) {
  const now = document.querySelector('.counter__now');
  let current = 0;

  // The photo crossing the middle of the screen is the current one.
  const watcher = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      current = plates.indexOf(entry.target);
      if (now) now.textContent = String(current + 1).padStart(2, '0');
    }
  }, { rootMargin: '-50% 0px -50% 0px' });
  plates.forEach((plate) => watcher.observe(plate));

  // Returns false past the last photo, so the key scrolls on to the end of the page as usual.
  const go = (step) => {
    const behavior = reducedMotion ? 'auto' : 'smooth';
    const index = current + step;
    if (index >= plates.length) return false;
    if (index < 0) scrollTo({ top: 0, behavior });
    else plates[index].querySelector('.plate__link').scrollIntoView({ behavior, block: 'center' });
    return true;
  };

  document.addEventListener('keydown', (event) => {
    if (document.querySelector('.pswp--open') || event.metaKey || event.ctrlKey || event.altKey) return;
    const step = ['ArrowDown', 'ArrowRight', 'j'].includes(event.key) ? 1 : ['ArrowUp', 'ArrowLeft', 'k'].includes(event.key) ? -1 : 0;
    if (step && go(step)) event.preventDefault();
  });
}
