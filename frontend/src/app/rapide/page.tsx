import type { Metadata } from "next";
import { BarreRapide } from "@/features/rapide/barre-rapide";

export const metadata: Metadata = { title: "Hermes, question rapide" };

export default function PageRapide() {
  return <BarreRapide />;
}
