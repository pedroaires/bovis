import api, { getApiErrorMessage } from "@/services/api";
import { ref, watch, computed } from 'vue'
import { presentTransaction } from '../utils/transactionPresenter';

export function useTransactionDetails(transactionId){
    const rawTransactionDetail = ref(null)
    const loading = ref(false);
    const error = ref(null);

    watch(transactionId, (newId) => {
        if(newId) {
            fetchTransactionDetails(newId);
        } else {
            rawTransactionDetail.value = null
        }
    }, {immediate: true});
    const transactionDetailed = computed(() => {
        if (!rawTransactionDetail.value) return null;
    
        return presentTransaction(rawTransactionDetail.value);
    })
    async function fetchTransactionDetails(transactionId){
        try {
            loading.value = true;
            error.value = null;
            rawTransactionDetail.value = null;
            const response = await api.getTransacaoById(transactionId);
            
            rawTransactionDetail.value = response.data;
            
        } catch (e) {
            console.error('Erro ao buscar itens da transação:', e);
            error.value = getApiErrorMessage(
                e,
                'Não foi possível carregar os detalhes desta transação.',
            );
        } finally {
            loading.value = false;
        }
    }
    return {
        loading,
        error,
        transactionDetailed,
        fetchTransactionDetails,
    }
}
