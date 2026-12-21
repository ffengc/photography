// Home page: every work in "Curated" or "Chronological" order, large or small photos (remembered per browser), and the masonry columns.
import './protect.js';
import { fadeImages, reveal } from './motion.js';

const STORAGE_KEY = 'photography:home';
const VIEWS = ['curated', 'timeline'];
const SIZES = ['large', 'small'];
// The real width of one column, so the browser downloads the right file. Keep in step with style.css:
// main is at most 1560px wide; side padding 48/32/18px; column gaps 56/40px (large) and 16/16/8px (small).
const IMAGE_SIZES = {
  large: '(min-width: 1561px) 704px, (min-width: 1101px) calc(50vw - 76px), (min-width: 701px) calc(50vw - 52px), calc(100vw - 36px)',
  small: '(min-width: 1561px) 354px, (min-width: 1101px) calc(25vw - 36px), (min-width: 701px) calc(33.4vw - 32px), calc(50vw - 22px)',
};

const main = document.querySelector('main');
const toolbar = document.querySelector('.toolbar');
const grids = [...document.querySelectorAll('.masonry')];

function load() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
  } catch {
    return {};
  }
}

function save() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // storage blocked: the choice isn't remembered
  }
}

const stored = load();
const state = {
  view: VIEWS.includes(stored.view) ? stored.view : 'curated',
  size: SIZES.includes(stored.size) ? stored.size : 'large',
};

// Put each tile into the currently shortest column, so the order still reads roughly left to right.
function layout(grid, force = false) {
  if (grid.closest('[hidden]')) return;
  const cols = parseInt(getComputedStyle(grid).getPropertyValue('--cols'), 10) || 1;
  const key = `${cols}:${state.size}`;
  if (!force && grid.dataset.layout === key) return;
  grid.dataset.layout = key;
  grid.tiles ||= [...grid.querySelectorAll('.tile')];
  const shown = grid.tiles.map((tile) => getComputedStyle(tile).display !== 'none'); // read everything before moving anything
  const columns = Array.from({ length: cols }, () => Object.assign(document.createElement('div'), { className: 'masonry__col' }));
  const heights = new Array(cols).fill(0);
  // Heights below each cover, relative to the column width: the caption, and the row of small photos.
  const captionHeight = state.size === 'large' ? 0.12 : 0;
  const stripHeight = 0.09;
  grid.tiles.forEach((tile, i) => {
    if (!shown[i]) {
      columns[0].append(tile);
      return;
    }
    const shortest = heights.indexOf(Math.min(...heights));
    columns[shortest].append(tile);
    heights[shortest] += 1 / Number(tile.dataset.ar) + captionHeight + ('strip' in tile.dataset ? stripHeight : 0);
  });
  grid.replaceChildren(...columns);
  grid.classList.add('is-laid');
}

function apply() {
  for (const section of document.querySelectorAll('section.view')) section.hidden = section.dataset.view !== state.view;
  main.dataset.size = state.size;
  for (const button of toolbar.querySelectorAll('button[data-view]')) button.setAttribute('aria-pressed', String(button.dataset.view === state.view));
  for (const button of toolbar.querySelectorAll('button[data-size]')) button.setAttribute('aria-pressed', String(button.dataset.size === state.size));
  for (const img of document.querySelectorAll('.tile__frame img')) img.sizes = IMAGE_SIZES[state.size];
  for (const grid of grids) layout(grid);
}

if (toolbar) {
  toolbar.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    if (button.dataset.view) state.view = button.dataset.view;
    if (button.dataset.size) state.size = button.dataset.size;
    save();
    apply();
  });
  toolbar.hidden = false;
}
apply();
fadeImages();
reveal(document.querySelectorAll('.reveal'));

let resizeTimer;
addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => grids.forEach((grid) => layout(grid)), 150);
});

// Hovering a small photo shows it in the big frame above; leaving the row brings the cover back.
// The first small photo is the cover itself: it goes the same way, and the frame keeps showing the cover.
// While a small photo is shown, the tile links to it, so a click opens that photo. On a phone, a tap on a small photo does.
const frameOf = (link) => link.querySelector('.tile__frame, .feature__frame');

function previewOf(frame) {
  let img = frame.querySelector('img.preview');
  if (!img) {
    img = Object.assign(document.createElement('img'), { className: 'preview', alt: '', decoding: 'async', draggable: false });
    frame.append(img);
  }
  return img;
}

// Start downloading a row's photos as soon as the pointer reaches it, so moving along the row feels instant.
const warmed = new WeakSet();
function warm(strip, sizes) {
  if (warmed.has(strip)) return;
  warmed.add(strip);
  for (const thumb of strip.querySelectorAll('.strip__thumb')) Object.assign(new Image(), { sizes, srcset: thumb.dataset.srcset });
}

function pointTo(link, href) {
  link.dataset.cover ||= link.getAttribute('href');
  link.setAttribute('href', href);
}

function show(thumb) {
  const link = thumb.closest('a.tile, a.feature');
  const strip = thumb.closest('.strip');
  const frame = frameOf(link);
  const sizes = frame.querySelector('img:not(.preview)').sizes || `${Math.round(frame.clientWidth)}px`;
  warm(strip, sizes);
  pointTo(link, thumb.dataset.href);
  strip.classList.add('is-scrubbing');
  for (const other of strip.querySelectorAll('.strip__thumb')) other.classList.toggle('is-active', other === thumb);
  const img = previewOf(frame);
  img.sizes = sizes;
  if (img.getAttribute('srcset') !== thumb.dataset.srcset) img.srcset = thumb.dataset.srcset;
  if (img.classList.contains('is-shown')) return; // already showing a photo: the browser swaps once the new one has loaded
  const wanted = thumb.dataset.srcset;
  img.decode().then(() => {
    if (img.getAttribute('srcset') === wanted && strip.classList.contains('is-scrubbing')) img.classList.add('is-shown');
  }, () => {});
}

function hide(link) {
  if (link.dataset.cover) link.setAttribute('href', link.dataset.cover);
  link.querySelector('.strip')?.classList.remove('is-scrubbing');
  for (const thumb of link.querySelectorAll('.strip__thumb.is-active')) thumb.classList.remove('is-active');
  frameOf(link).querySelector('img.preview')?.classList.remove('is-shown');
}

document.addEventListener('pointerover', (event) => {
  if (event.pointerType !== 'mouse') return;
  const thumb = event.target.closest('.strip__thumb');
  if (thumb) show(thumb);
});

document.addEventListener('pointerout', (event) => {
  if (event.pointerType !== 'mouse') return;
  const strip = event.target.closest('.strip');
  if (strip && !strip.contains(event.relatedTarget)) hide(strip.closest('a.tile, a.feature'));
});

// The photo being shown flies into place on its work page (browsers with cross-document view transitions).
document.addEventListener('click', (event) => {
  const link = event.target.closest('a.tile, a.feature');
  if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const thumb = event.target.closest('.strip__thumb');
  if (thumb) pointTo(link, thumb.dataset.href);
  for (const img of document.querySelectorAll('main img')) img.style.viewTransitionName = '';
  const preview = link.querySelector('img.preview.is-shown');
  const flying = preview || (thumb ? null : link.querySelector('.tile__frame img, .feature__frame img'));
  if (flying) flying.style.viewTransitionName = 'photo'; // a tap on a small photo without a preview just cross-fades
});

// Coming back (back button): bring every cover back and clear the name so the next click can use it again.
addEventListener('pageshow', () => {
  for (const img of document.querySelectorAll('main img')) img.style.viewTransitionName = '';
  for (const link of document.querySelectorAll('a[data-cover]')) hide(link);
});
