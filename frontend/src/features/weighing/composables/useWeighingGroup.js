import { ref } from "vue";
import api, { fetchAllPages, getApiErrorMessage } from "@/services/api";

export function useWeighingGroup(){
    const groupedWeighings = ref([]);
    const loading = ref(false);
    const totalElements = ref(0);
    const error = ref(null)

    async function fetchGroupedWeighings(){
        try {
            loading.value = true;
            const response = await fetchAllPages(
                (params) => api.fetchGroupedWeighings(params),
            );
            groupedWeighings.value = response.items.map((group) => ({
                ...group,
                data: group.date,
                totalBois: group.count,
                pesoMedio: group.averageWeight,
            }));
            totalElements.value = response.total;
        } catch (e) {
            console.error('Erro ao buscar pesagens agrupadas:', e)
            error.value = getApiErrorMessage(
                e,
                'Erro ao buscar pesagens agrupadas.',
            )
        } finally {
            loading.value = false;
        }
    }
    async function deleteGrouppedWeighing(selectedDate){
        try {
            loading.value = true;
            await api.deleteGroupedWeighing(selectedDate);
            await fetchGroupedWeighings();
            
        } catch (e) {
            console.error('Erro ao deletar grupo de pesagens:', e);
            error.value = getApiErrorMessage(e, 'Erro ao deletar grupo de pesagens.')
        } finally {
            loading.value = false;
        }
    }
    return {
        groupedWeighings,
        loading,
        error,
        fetchGroupedWeighings,
        deleteGrouppedWeighing
    }
}
