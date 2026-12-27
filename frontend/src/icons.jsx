// icons.jsx: the line icons used on the laptop and phone pages.
const Svg = ({ size = 20, children, ...p }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9"
       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...p}>{children}</svg>
);
export const MicIcon = (p) => <Svg {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></Svg>;
export const StopIcon = (p) => <Svg {...p}><rect x="7" y="7" width="10" height="10" rx="1.5" fill="currentColor" /></Svg>;
export const SendIcon = (p) => <Svg {...p}><path d="M12 19V5M6 11l6-6 6 6" /></Svg>;
export const SoundIcon = (p) => <Svg {...p}><path d="M4 10v4h4l5 4V6L8 10zM17 9a4 4 0 0 1 0 6" /></Svg>;
export const MuteIcon = (p) => <Svg {...p}><path d="M4 10v4h4l5 4V6L8 10zM17 10l4 4M21 10l-4 4" /></Svg>;
export const ChatIcon = (p) => <Svg {...p}><path d="M4 5h16v11H10l-5 4v-4H4z" /></Svg>;
export const KeysIcon = (p) => <Svg {...p}><rect x="3" y="6" width="18" height="12" rx="2" /><path d="M7 10h.01M11 10h.01M15 10h.01M8 14h8" /></Svg>;
export const LaptopIcon = (p) => <Svg {...p}><rect x="4" y="5" width="16" height="11" rx="1.5" /><path d="M2 20h20" /></Svg>;
export const FileIcon = (p) => <Svg {...p}><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5" /></Svg>;
export const CloseIcon = (p) => <Svg {...p}><path d="M18 6 6 18M6 6l12 12" /></Svg>;
