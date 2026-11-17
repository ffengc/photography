// Music page: the music video plays in place once its poster is clicked, the stage photos sit in masonry columns,
// and clicking a photo opens it full screen.
import './protect.js';
import { fadeImages, reveal, reducedMotion } from './motion.js';
import PhotoSwipeLightbox from '../vendor/photoswipe/photoswipe-lightbox.esm.min.js';

fadeImages();
reveal(document.querySelectorAll('.reveal'));

const modified = (event) => event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;

// Nothing is loaded from Bilibili until the visitor asks for the video.
const play = document.querySelector('a.song__play[data-embed]');
play?.addEventListener('click', (event) => {
  if (modified(event)) return;
  event.preventDefault();
  const frame = Object.assign(document.createElement('iframe'), {
    src: play.dataset.embed,
    title: play.getAttribute('aria-label'),
    allow: 'autoplay; fullscreen; picture-in-picture; encrypted-media',
    allowFullscreen: true,
    referrerPolicy: 'strict-origin-when-cross-origin',
  });
  frame.className = 'song__video';
  play.replaceWith(frame);
});

// Put each photo into the currently shortest column, so the order still reads roughly left to right (newest first).
const grid = document.getElementById('gallery');
const CAPTION = 0.08; // the caption under a photo, relative to the column width

function layout(force = false) {
  const cols = parseInt(getComputedStyle(grid).getPropertyValue('--cols'), 10) || 1;
  if (!force && grid.dataset.cols === String(cols)) return;
  grid.dataset.cols = String(cols);
  const columns = Array.from({ length: cols }, () => Object.assign(document.createElement('div'), { className: 'masonry__col' }));
  const heights = new Array(cols).fill(0);
  for (const shot of shots) {
    const shortest = heights.indexOf(Math.min(...heights));
    columns[shortest].append(shot);
    heights[shortest] += 1 / Number(shot.dataset.ar) + CAPTION;
  }
  grid.replaceChildren(...columns);
  grid.classList.add('is-laid');
}

// The full-screen view, like on a work page. It keeps the page's order (newest first), not the order of the columns.
function lightbox(links) {
  const box = new PhotoSwipeLightbox({
    dataSource: links,
    pswpModule: () => import('../vendor/photoswipe/photoswipe.esm.min.js'),
    bgOpacity: 1,
    showHideAnimationType: reducedMotion ? 'none' : 'zoom',
    showAnimationDuration: 350,
    hideAnimationDuration: 300,
    paddingFn: (viewport) => (viewport.x < 700 ? { top: 0, bottom: 0, left: 0, right: 0 } : { top: 40, bottom: 40, left: 40, right: 40 }),
  });
  box.init();
  return (event) => {
    const link = event.target.closest('a');
    const index = links.indexOf(link);
    if (index < 0 || modified(event)) return;
    event.preventDefault();
    box.loadAndOpen(index, undefined, { x: event.clientX, y: event.clientY });
  };
}

const shots = grid ? [...grid.querySelectorAll('.shot')] : [];
if (grid) {
  grid.addEventListener('click', lightbox(shots.map((shot) => shot.querySelector('a.shot__frame'))));
  layout(true);
  let timer;
  addEventListener('resize', () => {
    clearTimeout(timer);
    timer = setTimeout(() => layout(), 150);
  });
}

const studio = document.getElementById('studio');
if (studio) studio.addEventListener('click', lightbox([...studio.querySelectorAll('a.song__photo')]));
