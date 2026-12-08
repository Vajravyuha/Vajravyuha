import React from 'react';

// Realm emblems — hand-authored line art, stroke-based, no assets.
// Yggdrasil (Core): circuit world-tree · Atlas: the Load-Bearer's celestial pillar
// Heimdall: the All-Seeing eye above the Bifröst arcs.

export function YggdrasilEmblem({ size = 28, className = '', title }) {
  return (
    <svg className={className} viewBox="0 0 48 48" width={size} height={size} fill="none" role={title ? 'img' : 'presentation'} aria-label={title} aria-hidden={title ? undefined : true}>
      <defs>
        <linearGradient id="yg-grad" x1="24" y1="2" x2="24" y2="46" gradientUnits="userSpaceOnUse">
          <stop stopColor="#6DF0BE"/><stop offset=".45" stopColor="#2EE6A8"/><stop offset="1" stopColor="#0E9F6E"/>
        </linearGradient>
      </defs>
      {/* canopy branches */}
      <path d="M24 26V9" stroke="url(#yg-grad)" strokeWidth="2.4" strokeLinecap="round"/>
      <path d="M24 17 16 9" stroke="url(#yg-grad)" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M24 17l8-8" stroke="url(#yg-grad)" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M24 12 20.5 6.5" stroke="url(#yg-grad)" strokeWidth="1.6" strokeLinecap="round"/>
      <path d="M24 12l3.5-5.5" stroke="url(#yg-grad)" strokeWidth="1.6" strokeLinecap="round"/>
      {/* trunk */}
      <path d="M24 26c0 5-1.4 8.4-4.6 11" stroke="url(#yg-grad)" strokeWidth="2.2" strokeLinecap="round"/>
      <path d="M24 26c0 5 1.4 8.4 4.6 11" stroke="url(#yg-grad)" strokeWidth="2.2" strokeLinecap="round"/>
      <path d="M24 26v-3" stroke="url(#yg-grad)" strokeWidth="2.2" strokeLinecap="round"/>
      {/* roots — circuit forks */}
      <path d="M19.4 37 13 40.5h-6" stroke="url(#yg-grad)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M28.6 37 35 40.5h6" stroke="url(#yg-grad)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M21.5 41.5 19 45" stroke="url(#yg-grad)" strokeWidth="1.5" strokeLinecap="round"/>
      <path d="M26.5 41.5 29 45" stroke="url(#yg-grad)" strokeWidth="1.5" strokeLinecap="round"/>
      {/* solder nodes */}
      <circle cx="24" cy="7" r="1.7" fill="#6DF0BE"/>
      <circle cx="15.4" cy="7.6" r="1.3" fill="#2EE6A8"/>
      <circle cx="32.6" cy="7.6" r="1.3" fill="#2EE6A8"/>
      <circle cx="10.5" cy="40.5" r="1.4" fill="#2EE6A8"/>
      <circle cx="37.5" cy="40.5" r="1.4" fill="#2EE6A8"/>
      <circle cx="24" cy="26" r="1.9" fill="#0B0716" stroke="#6DF0BE" strokeWidth="1.5"/>
    </svg>
  );
}

export function AtlasEmblem({ size = 28, className = '', title }) {
  return (
    <svg className={className} viewBox="0 0 48 48" width={size} height={size} fill="none" role={title ? 'img' : 'presentation'} aria-label={title} aria-hidden={title ? undefined : true}>
      <defs>
        <linearGradient id="at-grad" x1="24" y1="2" x2="24" y2="46" gradientUnits="userSpaceOnUse">
          <stop stopColor="#FDE9BE"/><stop offset=".45" stopColor="#F5C15C"/><stop offset="1" stopColor="#C8892B"/>
        </linearGradient>
      </defs>
      {/* celestial sphere */}
      <circle cx="24" cy="13.5" r="9" stroke="url(#at-grad)" strokeWidth="2.1"/>
      <ellipse cx="24" cy="13.5" rx="9" ry="3.6" stroke="url(#at-grad)" strokeWidth="1.4"/>
      <ellipse cx="24" cy="13.5" rx="3.6" ry="9" stroke="url(#at-grad)" strokeWidth="1.4"/>
      {/* the bearing shoulders */}
      <path d="M6 36c6-7.5 11.5-11 18-11s12 3.5 18 11" stroke="url(#at-grad)" strokeWidth="2.5" strokeLinecap="round"/>
      {/* pillar treads */}
      <path d="M9 41.5h30" stroke="url(#at-grad)" strokeWidth="2" strokeLinecap="round"/>
      <path d="M13 46h22" stroke="url(#at-grad)" strokeWidth="1.5" strokeLinecap="round" opacity=".75"/>
    </svg>
  );
}

export function HeimdallEmblem({ size = 28, className = '', title }) {
  return (
    <svg className={className} viewBox="0 0 48 48" width={size} height={size} fill="none" role={title ? 'img' : 'presentation'} aria-label={title} aria-hidden={title ? undefined : true}>
      <defs>
        <linearGradient id="hd-arc1" x1="4" y1="0" x2="44" y2="0" gradientUnits="userSpaceOnUse">
          <stop stopColor="#FF5F6D"/><stop offset=".38" stopColor="#FFE066"/><stop offset=".62" stopColor="#3DF08B"/><stop offset="1" stopColor="#A855F7"/>
        </linearGradient>
        <radialGradient id="hd-eye" cx="24" cy="29" r="9" gradientUnits="userSpaceOnUse">
          <stop stopColor="#F4EEFF"/><stop offset=".55" stopColor="#9BB4FF"/><stop offset="1" stopColor="#3F3966"/>
        </radialGradient>
      </defs>
      {/* bifröst arcs */}
      <path d="M4 15a34 15 0 0 1 40 0" stroke="url(#hd-arc1)" strokeWidth="2.2" strokeLinecap="round" opacity=".95"/>
      <path d="M9 20.5a27 12 0 0 1 30 0" stroke="url(#hd-arc1)" strokeWidth="1.7" strokeLinecap="round" opacity=".6"/>
      {/* the All-Seeing eye */}
      <path d="M6 32.2C12.4 25.3 17.9 22 24 22s11.6 3.3 18 10.2c-6.4 5.9-11.9 8.8-18 8.8s-11.6-2.9-18-8.8Z" stroke="#C9B8FF" strokeWidth="2" strokeLinejoin="round"/>
      <circle cx="24" cy="32" r="6.2" fill="url(#hd-eye)"/>
      <circle cx="24" cy="32" r="2.5" fill="#0B0716"/>
    </svg>
  );
}
