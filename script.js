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

const buildSubpageClosing = () => {
  const subpageHeader = document.querySelector('.subpage-header');
  const footer = document.querySelector('body > .footer');

  if (!subpageHeader || !footer || document.querySelector('.night-cta--site')) return;

  const wordmark = subpageHeader.querySelector('.wordmark');
  if (wordmark) {
    wordmark.className = 'site-brand';
    wordmark.setAttribute('aria-label', 'The Showa House — Home');
    wordmark.innerHTML = '<img class="site-logo" src="/assets/showa-house-logo.webp" alt="" width="512" height="512"><span>The Showa House</span>';
  }

  const footerMessage = Array.from(footer.children).find((child) => child.matches('p'));
  const closingSections = Array.from(document.querySelectorAll('.access-cta'));
  const closingSection = closingSections.reverse().find((section) => section.querySelector('a[href*="airbnb."]'));
  const existingAirbnbLink = closingSection?.querySelector('a[href*="airbnb."]');
  const navigationAirbnbLink = document.querySelector('.nav-panel a[href*="airbnb."]');
  const airbnbLink = existingAirbnbLink || navigationAirbnbLink?.cloneNode(true);

  if (!airbnbLink) return;

  const nightSection = document.createElement('section');
  nightSection.className = 'night-cta night-cta--site';
  nightSection.setAttribute('aria-labelledby', 'subpage-night-cta-title');

  const nightImage = document.createElement('img');
  nightImage.src = '/assets/night.webp';
  nightImage.alt = 'Evening view across the quiet neighbourhood and hills near The Showa House';
  nightImage.loading = 'lazy';
  nightImage.decoding = 'async';

  const overlay = document.createElement('div');
  overlay.className = 'night-overlay';
  overlay.setAttribute('aria-hidden', 'true');

  const copy = document.createElement('div');
  copy.className = 'night-copy site-night-copy';

  const title = document.createElement('h2');
  title.id = 'subpage-night-cta-title';
  title.textContent = 'A home to remember.';

  const description = document.createElement('p');
  description.textContent = 'Experience life in a Showa-era Japanese home.';

  airbnbLink.className = 'button';
  airbnbLink.dataset.buttonLocation = 'subpage_night_cta';
  airbnbLink.innerHTML = 'View on Airbnb <span aria-hidden="true">↗</span>';

  copy.append(title, description, airbnbLink);
  nightSection.append(nightImage, overlay, copy);
  footer.before(nightSection);
  footerMessage?.remove();

  if (closingSection) {
    const actions = closingSection.querySelector('.access-cta-actions');
    actions?.querySelectorAll('a').forEach((link) => {
      const destination = new URL(link.href, window.location.href);
      if (destination.origin === window.location.origin && destination.pathname === '/' && /back to home/i.test(link.textContent)) {
        link.remove();
      }
    });
    if (actions && actions.querySelector('a')) {
      closingSection.classList.add('subpage-return-nav');
    } else {
      closingSection.remove();
    }
  }

  const footerIdentity = Array.from(footer.children).find((child) => child.matches('div:not(.footer-links):not(.footer-registration)'));
  const footerLinks = footer.querySelector(':scope > .footer-links');
  const footerRegistration = footer.querySelector(':scope > .footer-registration');
  const copyright = footer.querySelector(':scope > small');

  if (footerIdentity && footerLinks && footerRegistration && copyright) {
    footer.classList.add('footer--site');
    footerIdentity.classList.add('footer-identity');

    const identityCopy = document.createElement('div');
    identityCopy.append(...Array.from(footerIdentity.children));
    const footerLogo = document.createElement('img');
    footerLogo.className = 'footer-logo';
    footerLogo.src = '/assets/showa-house-logo.webp';
    footerLogo.alt = '';
    footerLogo.width = 512;
    footerLogo.height = 512;
    footerLogo.loading = 'lazy';
    footerLogo.decoding = 'async';
    footerIdentity.append(footerLogo, identityCopy);

    const hasHomeLink = Array.from(footerLinks.querySelectorAll('a')).some((link) => new URL(link.href, window.location.href).pathname === '/');
    if (!hasHomeLink) {
      const homeLink = document.createElement('a');
      homeLink.href = '/';
      homeLink.textContent = 'Home';
      footerLinks.prepend(homeLink);
    }

    const footerMain = document.createElement('div');
    footerMain.className = 'footer-site-main';
    footerMain.append(footerIdentity, footerLinks);

    const footerMeta = document.createElement('div');
    footerMeta.className = 'footer-site-meta';
    footerMeta.append(footerRegistration, copyright);
    footer.append(footerMain, footerMeta);
  }
};

buildSubpageClosing();

const footerIdentity = document.querySelector('.footer--site .footer-identity');
const footerLogo = footerIdentity?.querySelector('.footer-logo');
const footerName = footerIdentity?.querySelector('strong');

if (footerLogo && footerName) {
  const logoLink = document.createElement('a');
  logoLink.href = '/';
  logoLink.setAttribute('aria-label', 'The Showa House — Home');
  footerLogo.replaceWith(logoLink);
  logoLink.append(footerLogo);

  const nameLink = document.createElement('a');
  nameLink.href = '/';
  nameLink.textContent = footerName.textContent.trim();
  footerName.replaceChildren(nameLink);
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

const roomTourPlayer = document.querySelector('.room-tour-player');
const roomTourButton = roomTourPlayer?.querySelector('.room-tour-load');

if (roomTourPlayer && roomTourButton) {
  roomTourButton.addEventListener('click', () => {
    const videoId = roomTourPlayer.dataset.youtubeId;
    if (!videoId) return;

    if (typeof window.gtag === 'function') {
      window.gtag('event', 'room_tour_play', {
        page_path: `${window.location.pathname}${window.location.search}`,
        button_location: 'home_room_tour',
        video_id: videoId,
        video_url: `https://youtu.be/${videoId}`,
        transport_type: 'beacon',
      });
    }

    const iframe = document.createElement('iframe');
    iframe.src = `https://www.youtube-nocookie.com/embed/${videoId}?autoplay=1&playsinline=1&rel=0`;
    iframe.title = 'Inside a Traditional Japanese House Between Kyoto and Osaka | The Showa House Room Tour';
    iframe.allow = 'accelerometer; autoplay; encrypted-media; gyroscope; picture-in-picture; web-share';
    iframe.referrerPolicy = 'strict-origin-when-cross-origin';
    iframe.allowFullscreen = true;

    roomTourPlayer.replaceChildren(iframe);
    iframe.focus();
  }, { once: true });
}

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
