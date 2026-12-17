import { ref } from "vue";
import api, { fetchAllPages, getApiErrorMessage } from "@/services/api";

export function useWeighingDetails(){
    const weighings = ref([])
    const loading = ref(false)
    const error = ref(null)

    async function fetchIndividualWeighings(dataPesagem) {
        if(!dataPesagem) return
        loading.value = true;
        error.value = null;
        try {
            const response = await fetchAllPages(
                (params) => api.fetchIndividualWeighingsByDate(dataPesagem, params),
            );
            if (!response.items.length) {
                weighings.value = [];
                return;
            }

            const [cattleResult, breedResult] = await Promise.all([
                fetchAllPages((params) => api.getCattle(params)),
                fetchAllPages((params) => api.fetchRacas(params)),
            ]);
            const cattleById = new Map(
                cattleResult.items.map((cattle) => [cattle.cattleId, cattle]),
            );
            const breedById = new Map(
                breedResult.items.map((breed) => [breed.id, breed]),
            );

            weighings.value = response.items.map((weighing) => {
                const cattle = cattleById.get(weighing.cattleId);
                const breed = cattle ? breedById.get(cattle.breedId) : null;
                return {
                    ...weighing,
                    boiId: weighing.cattleId,
                    numeroBoi: cattle?.cattleNumber ?? String(weighing.cattleId),
                    racaBoi: breed?.displayName ?? breed?.name ?? '—',
                    peso: weighing.weight,
                    dataPesagem: weighing.recordedDate,
                    descricao: weighing.description,
                };
            });
        } catch (err) {
            console.error('Erro ao buscar pesagens individuais:', err);
            error.value = getApiErrorMessage(err, 'Erro ao carregar as pesagens.');
        } finally {
            loading.value = false;
        }
    }

    async function deleteIndividual(weighing) {
        try {
            loading.value = true;
            await api.deleteIndividualWeighing(weighing.id, {
                version: weighing.version,
            });
            return true;
        } catch (err) {
            console.error('Erro ao deletar pesagem individual:', err);
            error.value = getApiErrorMessage(err, 'Erro ao deletar a pesagem.');
            return false;
        } finally {
            loading.value = false;
        }
    }

    return{
        weighings,
        loading,
        error,

        fetchIndividualWeighings,
        deleteIndividual
    }
}
