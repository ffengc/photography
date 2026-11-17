// Light deterrents against casual saving: no context menu or dragging on photos.
// It covers every place a photo is shown: home page covers and rows, work pages, the Music page, and the full-screen view.
const PHOTOS = '.tile__frame, .feature__frame, .strip, .plate__link, .work-nav__thumb, .song__player, .song__studio, .shot__frame, .pswp';

for (const type of ['contextmenu', 'dragstart']) {
  document.addEventListener(type, (event) => {
    if (event.target instanceof Element && event.target.closest(PHOTOS)) event.preventDefault();
  });
}
