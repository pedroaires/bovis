export function useCattleStatus(customMap = {}) {
  const defaultMap = {
    ON_FARM: 'success',
    SOLD: 'warning',
    DEAD: 'error',
    REMOVED: 'grey',
    NA_FAZENDA: 'success',
    VENDIDO: 'warning',
    ABATIDO: 'error',
    MORTO: 'error',
  };
  
  const finalMap = { ...defaultMap, ...customMap };

  const statusLabels = {
    ON_FARM: 'Na Fazenda',
    SOLD: 'Vendido',
    DEAD: 'Morto',
    REMOVED: 'Removido',
    NA_FAZENDA: 'Na Fazenda',
    VENDIDO: 'Vendido',
    ABATIDO: 'Abatido',
    MORTO: 'Morto',
  };

  const getColor = (statusValue) => {
    return finalMap[statusValue] ?? 'default';
  };

  const getLabel = (statusValue) => {
    return statusLabels[statusValue] ?? statusValue ?? '—';
  };

  const getIcon = (statusValue) => {
    const icons = {
      ON_FARM: 'mdi-barn',
      SOLD: 'mdi-cash',
      DEAD: 'mdi-close-octagon',
      REMOVED: 'mdi-archive',
      NA_FAZENDA: 'mdi-barn',
      VENDIDO: 'mdi-cash',
      ABATIDO: 'mdi-close-octagon',
    };
    return icons[statusValue] ?? 'mdi-help-circle';
  };

  return {
    getColor,
    getLabel,
    getIcon,
  };
}
