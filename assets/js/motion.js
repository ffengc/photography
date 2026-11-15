// Shared motion: photos fade in once loaded, and blocks rise in as they scroll into view.
// Nothing animates when there is nothing to wait for: a photo that is already loaded appears at once,
// and blocks appear at once while the page is being scrolled quickly.
window.__motion = true;

export const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

const FAST_SCROLL = 1000; // px per second
let speed = 0;
let lastY = scrollY;
let lastTime = performance.now();
addEventListener('scroll', () => {
  const now = performance.now();
  if (now > lastTime) speed = (Math.abs(scrollY - lastY) / (now - lastTime)) * 1000;
  lastY = scrollY;
  lastTime = now;
}, { passive: true });
const scrollingFast = () => speed > FAST_SCROLL && performance.now() - lastTime < 200;

export function fadeImages(scope = document) {
  for (const img of scope.querySelectorAll('img.fade:not(.is-loaded)')) {
    if (img.complete && img.naturalWidth) img.classList.add('is-loaded', 'is-instant');
    else img.addEventListener('load', () => img.classList.add('is-loaded'), { once: true });
  }
}

const observer = reducedMotion || !('IntersectionObserver' in window)
  ? null
  : new IntersectionObserver((entries) => {
    const fast = scrollingFast();
    let delay = 0;
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      if (fast) {
        entry.target.classList.add('is-instant');
      } else {
        entry.target.style.setProperty('--delay', `${Math.min(delay, 180)}ms`);
        delay += 60; // blocks that appear together come in one after another
      }
      entry.target.classList.add('is-in');
      observer.unobserve(entry.target);
    }
  }, { rootMargin: '0px 0px 10% 0px' }); // start just before the block enters the screen

export function reveal(nodes) {
  for (const node of nodes) {
    if (observer) observer.observe(node);
    else node.classList.add('is-in');
  }
}
