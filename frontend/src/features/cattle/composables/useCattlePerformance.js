import { ref } from 'vue';
import api, { fetchAllPages, getApiErrorMessage } from "@/services/api";
import { presentCattle } from '../utils/cattlePresenter';

export function useCattlePerformance(
) {
    const options = ref({
        page: 1,
        itemsPerPage: 10,
    })
    const loading = ref(true);
    const error = ref(null);
    const cattleSummary = ref([])
    const totalElements = ref(0)
    const headers = ref([
        { title: 'Número', key: 'numero', sortable: false },
        { title: 'Raça', key: 'raca', sortable: false },
        { title: 'Estado', key: 'estadoBoi', sortable: false },
        { title: 'Última Pesagem', key: 'ultimaPesagem', sortable: false },
        { title: 'Peso Atual (kg)', key: 'pesoAtual', sortable: false },
        { title: 'GMD (kg/dia)', key: 'gmd', sortable: false },
        { title: 'Ações', key: 'actions', sortable: false, align: 'center' },
    ])
    let lookupsPromise = null

    async function getLookups() {
        if (!lookupsPromise) {
            lookupsPromise = Promise.all([
                fetchAllPages((params) => api.fetchCattlePerformance(params)),
                fetchAllPages((params) => api.fetchRacas(params)),
            ]).catch((error) => {
                lookupsPromise = null
                throw error
            })
        }
        return lookupsPromise
    }

    function buildRequestParams(filters = {}) {
        const { page, itemsPerPage } = options.value
        const params = {
            page,
            size: itemsPerPage > 0 ? itemsPerPage : 100,
        }
        const cattleNumber = String(filters.numeroBoi ?? '').trim()
        if (cattleNumber) params.cattleNumber = cattleNumber
        if (filters.racaId != null) params.breedId = filters.racaId
        if (filters.estadoBoi) params.status = filters.estadoBoi
        return params
    }

    async function fetchCattleSummary(filters = {}) {
        try {
            loading.value = true
            error.value = null
            const params = buildRequestParams(filters)
            const [response, lookups] = await Promise.all([
                api.getCattle(params),
                getLookups(),
            ])
            const [performance, breeds] = lookups
            const performanceById = new Map(
                performance.items.map((item) => [item.cattleId, item]),
            )
            const breedById = new Map(breeds.items.map((breed) => [breed.id, breed]))

            cattleSummary.value = response.data.items.map((item) => presentCattle(
                item,
                breedById.get(item.breedId),
                performanceById.get(item.cattleId),
            ))
            totalElements.value = response.data.total
        } catch (e) {
            console.error('Erro ao buscar sumário de desempenho:', e)
            error.value = getApiErrorMessage(e, 'Não foi possível carregar o desempenho do gado.')
        } finally {
            loading.value = false
        }
    }

    function onOptionsUpdate(newOpts, filters = {}){
        options.value = { ... newOpts }
        fetchCattleSummary(filters)
    }

    return {
        cattleSummary,
        loading,
        error,
        totalElements,
        options,
        headers,

        fetchCattleSummary,
        onOptionsUpdate
    }
}
