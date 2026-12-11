import qrcode from './qrVendor.js';

export type QrGraphic = {
  viewBox: string;
  path: string;
  modules: number;
};

export function encodeQrSvg(text: string, margin = 4): QrGraphic {
  const qr = qrcode(0, 'M');
  qr.addData(text, 'Byte');
  qr.make();
  const count = qr.getModuleCount();
  const total = count + margin * 2;
  const parts: string[] = [];
  for (let r = 0; r < count; r += 1) {
    for (let c = 0; c < count; c += 1) {
      if (qr.isDark(r, c)) {
        parts.push(`M${c + margin},${r + margin}h1v1h-1z`);
      }
    }
  }
  return {
    viewBox: `0 0 ${total} ${total}`,
    path: parts.join(''),
    modules: count,
  };
}
