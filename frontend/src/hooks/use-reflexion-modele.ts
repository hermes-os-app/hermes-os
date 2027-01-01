import { useMutation, useQueryClient } from "@tanstack/react-query";
import { systemClient } from "@/services/client";

/** Active ou coupe durablement la réflexion d'un modèle (2026-10-01), puis
 *  relit la liste des modèles : l'état affiché vient du serveur, jamais
 *  d'une supposition locale. */
export function useSetReflexionModele() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tag, active }: { tag: string; active: boolean | null }) =>
      systemClient.setReflexion(tag, active),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["system", "models"] });
    },
  });
}
