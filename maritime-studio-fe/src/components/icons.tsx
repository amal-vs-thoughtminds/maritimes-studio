import { AlertTriangle, Anchor, BookOpen, Bot, CalendarRange, Clock, Cloud, Coins, Compass, Droplets, Fuel, HardHat, Leaf, Radar, Radio, Route, Scale, ShieldCheck, Ship, Siren, Timer, Truck, Waves } from "lucide-react";

const map = {
  anchor: Anchor, timer: Timer, route: Route, cloud: Cloud, leaf: Leaf, shield: ShieldCheck, alert: AlertTriangle, fuel: Fuel, scale: Scale, ship: Ship, waves: Waves,
  radar: Radar, clock: Clock, coins: Coins, book: BookOpen,
  calendar: CalendarRange, hardhat: HardHat, radio: Radio, compass: Compass, siren: Siren, droplets: Droplets, truck: Truck,
};

export function TemplateIcon({ name, className = "size-5" }: { name?: string; className?: string }) {
  const I = (name && map[name as keyof typeof map]) || Bot;
  return <I className={className} aria-hidden />;
}

const MARKS: Record<string, { bg: string; fg: string; text: string }> = {
  openai: { bg: "#10a37f", fg: "#fff", text: "AI" }, gemini: { bg: "#4c8df6", fg: "#fff", text: "G" }, anthropic: { bg: "#d97757", fg: "#fff", text: "A" },
  azure_openai: { bg: "#0078d4", fg: "#fff", text: "Az" }, vertex_ai: { bg: "#34a853", fg: "#fff", text: "Vx" }, bedrock: { bg: "#ff9900", fg: "#111", text: "Br" },
  mistral: { bg: "#fa520f", fg: "#fff", text: "M" }, groq: { bg: "#f55036", fg: "#fff", text: "Gq" }, deepseek: { bg: "#4d6bfe", fg: "#fff", text: "D" },
  xai: { bg: "#111", fg: "#fff", text: "xAI" }, openrouter: { bg: "#6467f2", fg: "#fff", text: "OR" }, ollama: { bg: "#e5e7eb", fg: "#111", text: "Ol" },
  openai_compatible: { bg: "#081757", fg: "#e3ff67", text: "{ }" },
};

export function ProviderMark({ type, size = 36 }: { type: string; size?: number }) {
  const m = MARKS[type] ?? { bg: "#081757", fg: "#fff", text: type.slice(0, 2).toUpperCase() };
  return (
    <span aria-hidden className="inline-grid shrink-0 place-items-center rounded-xl font-bold" style={{ width: size, height: size, background: m.bg, color: m.fg, fontSize: size * 0.34 }}>
      {m.text}
    </span>
  );
}
