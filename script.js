const menu = document.querySelector('.menu-button');
const panel = document.querySelector('.nav-panel');

const gaMeasurementId = 'G-9S9R03QQG8';

if (typeof window.gtag !== 'function') {
  window.dataLayer = window.dataLayer || [];
  window.gtag = function gtag() {
    window.dataLayer.push(arguments);
  };

  const gaScript = document.createElement('script');
  gaScript.async = true;
  gaScript.src = `https://www.googletagmanager.com/gtag/js?id=${gaMeasurementId}`;
  document.head.append(gaScript);

  window.gtag('js', new Date());
  window.gtag('config', gaMeasurementId);
}

const getAirbnbButtonLocation = (link) => {
  if (link.dataset.buttonLocation) return link.dataset.buttonLocation;
  if (link.closest('.nav-panel')) return 'navigation';
  if (link.closest('.hero')) return 'hero';
  if (link.closest('.stay-essentials')) return 'stay_essentials';
  if (link.closest('.floor-plan')) return 'floor_plan';
  if (link.closest('.footer')) return 'footer';
  return 'content';
};

document.addEventListener('click', (event) => {
  if (!(event.target instanceof Element)) return;

  const link = event.target.closest('a[href*="airbnb."]');
  if (!link || typeof window.gtag !== 'function') return;

  window.gtag('event', 'airbnb_click', {
    page_path: `${window.location.pathname}${window.location.search}`,
    button_location: getAirbnbButtonLocation(link),
    link_url: link.href,
    transport_type: 'beacon',
  });
});

if (menu && panel) {
  const closeMenu = () => {
    panel.classList.remove('open');
    menu.setAttribute('aria-expanded', 'false');
  };

  menu.addEventListener('click', () => {
    const open = panel.classList.toggle('open');
    menu.setAttribute('aria-expanded', String(open));
  });

  panel.querySelectorAll('a').forEach((link) => link.addEventListener('click', closeMenu));

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && panel.classList.contains('open')) {
      closeMenu();
      menu.focus();
    }
  });

  document.addEventListener('click', (event) => {
    if (!panel.contains(event.target) && !menu.contains(event.target)) closeMenu();
  });

  window.addEventListener('resize', () => {
    if (window.innerWidth > 900) closeMenu();
  });
}

const floorPlanOpen = document.querySelector('.floor-plan-open');
const floorPlanDialog = document.querySelector('.floor-plan-dialog');
const floorPlanClose = document.querySelector('.floor-plan-close');

if (floorPlanOpen && floorPlanDialog && floorPlanClose) {
  floorPlanOpen.addEventListener('click', () => {
    floorPlanDialog.showModal();
  });

  floorPlanClose.addEventListener('click', () => {
    floorPlanDialog.close();
    floorPlanOpen.focus();
  });

  floorPlanDialog.addEventListener('click', (event) => {
    if (event.target === floorPlanDialog) {
      floorPlanDialog.close();
      floorPlanOpen.focus();
    }
  });
}
