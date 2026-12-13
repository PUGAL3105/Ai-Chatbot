import React from "react";

export const RoadRescueLogo: React.FC<{ size?: number }> = ({ size = 44 }) => (
  <svg width={size} height={size} viewBox="0 0 64 52" fill="none" aria-hidden="true">
    <path
      d="M10 44C14 26 22 10 34 8C44 6.5 52 12 49 21C46.5 28 38 30 32 30L46 44H34L23 32L18 44H10Z"
      fill="#ffffff"
    />
    <path
      d="M14 44C18 28 25 13 35 11C41 10 46 13 44 19"
      stroke="#ff7a29"
      strokeWidth="3.2"
      strokeLinecap="round"
    />
    <path
      d="M28 31L39 44"
      stroke="#ff7a29"
      strokeWidth="2.8"
      strokeLinecap="round"
    />
  </svg>
);

export const RobotAvatarIcon: React.FC<{ size?: number }> = ({ size = 34 }) => (
  <svg width={size} height={size} viewBox="0 0 40 40" fill="none" aria-hidden="true">
    <circle cx="20" cy="20" r="20" fill="#e6f0ff" />
    <rect x="10" y="12" width="20" height="16" rx="7" fill="#ffffff" stroke="#0d5bd9" strokeWidth="2" />
    <rect x="13" y="15" width="14" height="9" rx="4" fill="#0c1a36" />
    <circle cx="17" cy="19.5" r="1.6" fill="#5ce1ff" />
    <circle cx="23" cy="19.5" r="1.6" fill="#5ce1ff" />
    <path d="M17.5 22C18.8 23 21.2 23 22.5 22" stroke="#5ce1ff" strokeWidth="1.4" strokeLinecap="round" />
    <path d="M8 18V22M32 18V22" stroke="#0d5bd9" strokeWidth="2.4" strokeLinecap="round" />
  </svg>
);

export const HeroRobotIllustration: React.FC = () => (
  <svg width="132" height="122" viewBox="0 0 140 130" fill="none" aria-hidden="true">
    {/* Body */}
    <rect x="42" y="76" width="56" height="46" rx="22" fill="#f8fbff" stroke="#c8daf5" strokeWidth="2" />
    <path d="M62 94L67 107M64 94H72C75 94 76 99 71 100L76 107" stroke="#ff7a29" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    {/* Head & Headset */}
    <path d="M36 45C36 28 50 18 70 18C90 18 104 28 104 45" stroke="#0c2654" strokeWidth="5" strokeLinecap="round" />
    <rect x="38" y="26" width="64" height="48" rx="22" fill="#ffffff" stroke="#c8daf5" strokeWidth="2" />
    <rect x="47" y="36" width="46" height="29" rx="14" fill="#091b3e" />
    {/* Eyes & Smile */}
    <ellipse cx="60" cy="48" rx="4.5" ry="5" fill="#4ce2ff" />
    <ellipse cx="80" cy="48" rx="4.5" ry="5" fill="#4ce2ff" />
    <path d="M62 56C66 60 74 60 78 56" stroke="#4ce2ff" strokeWidth="2.5" strokeLinecap="round" />
    {/* Headset earcups & mic */}
    <rect x="30" y="39" width="10" height="22" rx="5" fill="#0c2654" />
    <rect x="100" y="39" width="10" height="22" rx="5" fill="#0c2654" />
    <path d="M35 58C38 66 48 68 58 67" stroke="#0c2654" strokeWidth="2.4" strokeLinecap="round" />
    {/* Thumbs up */}
    <path d="M104 92C109 86 112 79 115 78C118 77 119 82 117 87H123C126 87 127 90 125 94L123 102C122 105 119 107 115 107H104V92Z" fill="#ffffff" stroke="#c8daf5" strokeWidth="2" />
  </svg>
);

export const HeroTowTruckIllustration: React.FC = () => (
  <svg width="210" height="122" viewBox="0 0 220 130" fill="none" aria-hidden="true">
    {/* Scenic road & orange curve */}
    <path d="M175 8C198 30 210 64 205 102" stroke="#ff7a29" strokeWidth="6" strokeLinecap="round" opacity="0.85" />
    <path d="M10 108L215 92V124H10V108Z" fill="#3a4c6e" />
    <path d="M18 117L210 103" stroke="#ffffff" strokeWidth="2" strokeDasharray="10 8" opacity="0.8" />
    {/* Tow Truck Flatbed & Cab */}
    <path d="M36 96H198V86H110L106 54H78L66 68V96Z" fill="#ff9233" stroke="#d96214" strokeWidth="1.8" strokeLinejoin="round" />
    <path d="M80 60H101L103 73H74L80 60Z" fill="#dbeafe" />
    <rect x="86" y="48" width="10" height="5" rx="2.5" fill="#ff5a1f" />
    {/* White SUV on Flatbed */}
    <path d="M116 84H192L188 68L174 56H136L122 68L116 84Z" fill="#ffffff" stroke="#9db5d8" strokeWidth="1.8" strokeLinejoin="round" />
    <path d="M138 60H170L180 70H128L138 60Z" fill="#cfe2ff" />
    <circle cx="134" cy="84" r="8" fill="#1b2a47" />
    <circle cx="134" cy="84" r="3.5" fill="#dbeafe" />
    <circle cx="176" cy="84" r="8" fill="#1b2a47" />
    <circle cx="176" cy="84" r="3.5" fill="#dbeafe" />
    {/* Truck wheels */}
    <circle cx="82" cy="98" r="10" fill="#111d36" />
    <circle cx="82" cy="98" r="4.5" fill="#e2ecff" />
    <circle cx="152" cy="96" r="10" fill="#111d36" />
    <circle cx="152" cy="96" r="4.5" fill="#e2ecff" />
  </svg>
);

export const SidebarRoadGraphic: React.FC = () => (
  <svg width="100%" height="74" viewBox="0 0 240 74" fill="none" preserveAspectRatio="none" aria-hidden="true">
    <path d="M0 58C70 30 140 22 240 46V74H0V58Z" fill="#091329" />
    <path d="M0 64C75 34 150 28 240 52" stroke="#ff7a29" strokeWidth="2.5" />
    <path d="M10 70C85 42 155 38 240 60" stroke="rgba(255,255,255,0.45)" strokeWidth="2" strokeDasharray="10 8" />
  </svg>
);

export const MapPinCarIllustration: React.FC = () => (
  <svg width="160" height="118" viewBox="0 0 170 120" fill="none" aria-hidden="true">
    {/* Folded Map */}
    <path d="M18 86L56 72L102 86L148 70L154 98L102 112L56 98L12 110L18 86Z" fill="#eef4ff" stroke="#c5d7f2" strokeWidth="2" />
    <path d="M56 72V98M102 86V112" stroke="#c5d7f2" strokeWidth="1.8" />
    <path d="M30 92L74 84L118 96L142 82" stroke="#ff9d42" strokeWidth="3" strokeLinecap="round" strokeDasharray="5 4" />
    {/* Red Map Pin */}
    <path d="M84 18C72 18 63 27 63 39C63 54 84 74 84 74C84 74 105 54 105 39C105 27 96 18 84 18Z" fill="#e53935" />
    <circle cx="84" cy="39" r="8.5" fill="#ffffff" />
    {/* Blue Sedan */}
    <path d="M88 94H148L144 82L132 74H106L94 82L88 94Z" fill="#1d6ef5" />
    <path d="M108 77H130L138 84H100L108 77Z" fill="#dbeafe" />
    <circle cx="102" cy="95" r="6" fill="#0c1a36" />
    <circle cx="136" cy="95" r="6" fill="#0c1a36" />
  </svg>
);
