export function presentCattle(cattle, breed, performance) {
  const latestWeight = performance?.latestWeight ?? null;
  const latestDate = performance?.latestDate ?? null;

  return {
    ...cattle,
    id: cattle.cattleId,
    numero: cattle.cattleNumber,
    raca: breed?.displayName ?? breed?.name ?? '—',
    estadoBoi: cattle.status,
    peso: latestWeight,
    pesoAtual: latestWeight,
    dataUltimaPesagem: latestDate,
    ultimaPesagem: latestDate,
    gmd: performance?.gmd ?? null,
  };
}
