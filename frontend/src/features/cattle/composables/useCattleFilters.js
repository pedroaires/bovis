import { ref, computed, onMounted } from "vue"
import api, { fetchAllPages } from "@/services/api"
export function useCattleFilters(){
    const filters = ref({
        racaId: null,
        numeroBoi: null,
        estadoBoi: null,
    })

    const filterLabels = ref({
        numeroBoi: 'Número',
        racaId: 'Raça',
        estadoBoi: 'Estado',
    })

    const estadosOptions = ref([
        { title: 'Na Fazenda', value: 'ON_FARM' },
        { title: 'Vendido', value: 'SOLD' },
        { title: 'Morto', value: 'DEAD' },
        { title: 'Removido', value: 'REMOVED' },
    ])

    const racas = ref([])

    const filterFormatters = computed(() => {
        return {
            racaId: (value) => {
                const raca = racas.value.find(r => r.id === value)
                return raca ? raca.displayName : value
            },
            estadoBoi: (value) => {
                const estado = estadosOptions.value.find(e => e.value === value)
                return estado ? estado.title : value
            },
        }
    })
    async function fetchRacas() {
        try {
            const response = await fetchAllPages((params) => api.fetchRacas(params))
            racas.value = response.items
        } catch (error) {
            console.error('Erro ao buscar raças:', error)
            throw error
        }
    }
    function resetFilters() {
        filters.value = {
            racaId: null,
            numeroBoi: null,
            estadoBoi: null,
        }
    }
    onMounted(() => {
        fetchRacas()
    })

    return {
        filters,
        filterLabels,
        estadosOptions,
        racas,
        filterFormatters,

        fetchRacas,
        resetFilters
    }
}
