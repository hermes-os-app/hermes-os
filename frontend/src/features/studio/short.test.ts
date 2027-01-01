import { expect, it } from "vitest";
import { ajouterOuverture, choisirOuverture, etapeCourante, etapes, nouveauShort, ouvertures, valider } from "./short";
import { filmDe, modifierBloc, TABLEAU_VIDE } from "./tableau";

const texte = "Orphée se retourna trop tôt. Il avait promis de ne pas regarder. Personne ne revient deux fois.";
const depart = () => nouveauShort(TABLEAU_VIDE, texte);
const etat = (t = depart(), id = "texte") => etapes(t).find((e) => e.id === id)!;

it("le parcours s'arrête à chaque étape : rien ne se valide seul", () => {
  const t = depart();
  expect(etat(t).pret).toBe(true);
  expect(etapeCourante(etapes(t))?.id).toBe("texte");
  expect(etat(t).ou).toContain("plus de 61");
  const apres = valider(t, "texte", true);
  expect(etapeCourante(etapes(apres))?.id).toBe("voix");
  expect(etat(apres, "voix").pret).toBe(false);
});

it("rouvrir une étape rouvre celles qui en dépendent", () => {
  let t = depart();
  for (const e of ["texte", "voix", "personnages"] as const) t = valider(t, e, true);
  expect(valider(t, "voix", false).parcours?.valides).toEqual(["texte"]);
});

it("deux accroches ne jouent jamais l'une après l'autre", () => {
  let t = ajouterOuverture(depart(), "Un regard, et elle disparut.");
  const [a, b] = ouvertures(t);
  expect(t.plans.map((p) => p.id).slice(0, 2)).toEqual([a.id, b.id]);
  for (const p of [a, b]) t = modifierBloc(t, t.blocs.find((x) => x.plan === p.id)!.id, { colonne: "video", choisi: `/${p.id}.mp4`, fichiers: [`/${p.id}.mp4`] });
  expect(filmDe(t).map((f) => f.plan.id)).toEqual([a.id]);
  t = choisirOuverture(t, b.id);
  expect(filmDe(t).map((f) => f.plan.id)).toEqual([b.id]);
  expect(choisirOuverture(t, "plan_3")).toBe(t);
});
