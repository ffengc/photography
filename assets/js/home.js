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

// The clicked cover flies into place at the top of its work page (browsers with cross-document view transitions).
document.addEventListener('click', (event) => {
  const link = event.target.closest('a.tile, a.feature');
  if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  for (const img of document.querySelectorAll('main img')) img.style.viewTransitionName = '';
  link.querySelector('.tile__frame img, .feature__frame img').style.viewTransitionName = 'photo';
});

// Coming back (back button): clear the name so the next click can use it again.
addEventListener('pageshow', () => {
  for (const img of document.querySelectorAll('main img')) img.style.viewTransitionName = '';
});
