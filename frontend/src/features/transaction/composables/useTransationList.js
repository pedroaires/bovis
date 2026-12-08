import api, { fetchAllPages, getApiErrorMessage } from "@/services/api";
import { presentTransaction } from '../utils/transactionPresenter';
import { ref } from 'vue';
export function useTransactionList(){
    const loading = ref(false);
    const transactions = ref([])
    const error = ref(null)

    async function fetchTransactions() {
        loading.value = true;
        error.value = null;
        try {
            const response = await fetchAllPages(
                (params) => api.getTransactionsList(params),
            );
            transactions.value = response.items.map(presentTransaction);
        } catch (e) {
            console.error('Erro ao buscar dados do backend:', e);
            error.value = getApiErrorMessage(
                e,
                'Não foi possível carregar as transações.',
            );
        } finally {
            loading.value = false;
        }
    }
    return {
        loading,
        error,
        transactions,
        fetchTransactions
    }
}
