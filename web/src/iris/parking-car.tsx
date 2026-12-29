import { Mark } from "./parts";

export function ParkingCar() {
  return (
    <div className="park-art">
      <svg className="park-car" viewBox="0 -16 348 153" aria-hidden="true">
      <defs>
      <symbol id="park-symbol" viewBox="0 0 46 34" fill="none" stroke="currentColor" strokeWidth="4.25"><rect x="3" y="3" width="25" height="28" rx="10" opacity=".58"/><rect x="18" y="3" width="25" height="28" rx="10"/></symbol>
        <linearGradient id="tpaint" x2="0" y2="1"><stop stopColor="var(--hood)"/><stop offset="1" stopColor="var(--brand)"/></linearGradient>
        <linearGradient id="tglass" x2=".8" y2="1"><stop stopColor="var(--glass)"/><stop offset=".95" stopColor="var(--car-dark)"/></linearGradient>
        <clipPath id="tp-windscreen"><path d="M78 52Q82 42 100 41Q174 36 248 41Q265 42 270 52L291 93Q174 87 57 93Z"/></clipPath>
      </defs>
      <path fill="var(--haze)" d="M0 65h21V49h24v13h19V31h30v30h15V21h22v34h71V39h13V23h40v29h11V32h39v29h18V44h25v93H0Z"/>
      <circle cx="262" cy="36" r="20" fill="var(--snow)" opacity=".75"/>
      <path fill="var(--city)" d="M0 91h11V77h28v12h17V63h41v25h141V59h36V44h20v42h27V68h27v69H0Z"/>
      <g stroke="var(--city)" strokeWidth="4"><path d="M311 45v87"/></g>
      <rect x="295" y="19" width="32" height="32" rx="6" fill="var(--brand)"/>
      <path d="M307 42V28h6a4.5 4.5 0 0 1 0 9h-5" stroke="var(--snow)" strokeWidth="3.3" strokeLinecap="round" fill="none"/>
      <path fill="var(--glass)" d="M20 88l35 2v8l-33-2Zm308 0-35 2v8l33-2Z"/>
      <path fill="var(--brand)" d="M13 85q1-7 16-6t16 14H20q-8 0-7-8Zm322 0q-1-7-16-6t-16 14h25q8 0 7-8Z"/>
      <path fill="var(--paint)" d="m39 107 31-58Q77 34 99 34q75-6 150 0 23 0 29 15l31 58Z"/>
      <path fill="var(--car-dark)" d="m51 94 23-43q5-12 25-13 75-5 150 0 20 1 25 13l23 43Z"/>
      <g clipPath="url(#tp-windscreen)">
        <rect x="54" y="36" width="240" height="62" fill="url(#tglass)"/>
        <path className="park-left-glass" fill="var(--glint)" opacity=".19" d="M50 95h42l70-59H58Z"/>
        <g fill="var(--glass)">
          <rect x="94" y="61" width="33" height="29" rx="10"/>
          <rect x="218" y="61" width="33" height="29" rx="10"/>
          <rect x="84" y="82" width="54" height="24" rx="8"/>
          <rect x="207" y="82" width="54" height="24" rx="8"/>
        </g>
        <path stroke="var(--glint)" opacity=".29" fill="none" strokeWidth="5" d="M180 33l-74 62m180-55-64 53"/>
        <circle cx="232" cy="100" r="22" stroke="var(--car-dark)" strokeWidth="6" fill="none"/>
        <rect x="157" y="47" width="34" height="8" rx="4" fill="var(--car-dark)"/>
        <path stroke="var(--car-dark)" strokeWidth="3" d="M174 37v11"/>
        <g transform="translate(82 71) rotate(-4)">
          <rect width="43" height="22" rx="3" fill="var(--snow)"/>
          <rect x="2" y="2" width="39" height="18" rx="2" fill="var(--brand)"/>
          <use href="#park-symbol" x="6" y="6" width="13" height="10" color="var(--snow)"/>
          <path d="M26 6h4v4h-4Zm6 0h4v4h-4Zm-6 6h4v4h-4Zm6 0h2v2h2v2h-4Z" fill="var(--snow)"/>
        </g>
      </g>
      <path fill="url(#tpaint)" d="M17 141v-13q0-20 29-34 124-9 256 0 29 14 29 34v13Z"/>
      <path fill="var(--hood)" d="M52 96q122-7 244 0l-51 26H104Z"/>
      <path fill="var(--stamp)" d="m56 96 49 26-11 2Zm236 0-49 26 11 2Z"/>
      <path fill="var(--glass)" d="M28 117q6-10 14-9l44 12 9 11-56-4q-13-1-11-10Zm292 0q-6-10-14-9l-44 12-9 11 56-4q13-1 11-10ZM106 132q68-6 136 0l-4 9H110Z"/>
      <path className="park-lamp" fill="var(--snow)" d="m33 118 7-6 38 11-39-2Zm282 0-7-6-38 11 39-2Z"/>
      <path className="park-halo" opacity="0" fill="var(--gold)" d="m33 115-33 9v13h77l-2-13Zm282 0 33 9v13h-77l2-13Z"/>
      <use href="#park-symbol" x="166" y="112" width="16" height="12" color="var(--snow)"/>
          </svg>
      <div className="park-wordmark"><Mark />Твин</div>
    </div>
  );
}
