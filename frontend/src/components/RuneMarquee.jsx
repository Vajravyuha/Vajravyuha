import React from 'react';

// Decorative rune ticker — pure letterforms, no meaning implied. Hidden from
// assistive tech; frozen under reduced motion via the global media query.
const LINE = 'ᚠ ᚢ ᚦ ᚨ ᚱ ᚲ YGGDRASIL ᚷ ᚹ ᚺ ᚾ ᛁ ᛋ THE WORLD-TREE HOLDS ᛏ ᛒ ᛖ ᛗ ᛚ ᛟ ATLAS BEARS THE SKY ᛞ ᚱ HEIMDALL WATCHES THE BRIDGE ᛁ ᚾ NEXUS ᛝ DEPLOYS PASS THROUGH ATLAS ';
export default function RuneMarquee() {
  return (
    <div className="rune-marquee" aria-hidden="true">
      <div className="rune-marquee-track"><span>{LINE}</span><span>{LINE}</span></div>
    </div>
  );
}
