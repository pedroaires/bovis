function presentOperation(operation) {
  return operation === 'PURCHASE' ? 'COMPRA' : 'VENDA';
}

function presentPricingModel(pricingModel) {
  return pricingModel === 'BY_WEIGHT' ? 'PESO' : 'UNIDADE';
}

export function presentTransaction(transaction) {
  return {
    ...transaction,
    data: transaction.transactionDate,
    operacao: presentOperation(transaction.operation),
    modeloTransacao: presentPricingModel(transaction.pricingModel),
    contraParte: transaction.counterparty,
    valor: transaction.total,
    descricao: transaction.description,
    itens: transaction.items?.map((item) => ({
      ...item,
      numero: item.cattleNumber,
      raca: item.breedName,
      peso: item.commercialWeight,
      valor: item.itemValue,
    })),
  };
}
