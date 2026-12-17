import { ref } from 'vue'
import api, { fetchAllPages, getApiErrorMessage } from '@/services/api.js'
import { presentCattle } from '../utils/cattlePresenter'

export function useActiveCattle() {
  const cattle = ref([])
  const loading = ref(false)
  const error = ref(null)

  const fetchActiveCattle = async () => {
    loading.value = true
    error.value = null
    try {
      const [cattleResult, performanceResult, breedResult] = await Promise.all([
        fetchAllPages((params) => api.getCattle(params), { status: 'ON_FARM', archived: false }),
        fetchAllPages((params) => api.fetchCattlePerformance(params)),
        fetchAllPages((params) => api.fetchRacas(params)),
      ])
      const performanceById = new Map(
        performanceResult.items.map((item) => [item.cattleId, item]),
      )
      const breedById = new Map(breedResult.items.map((breed) => [breed.id, breed]))
      cattle.value = cattleResult.items.map((item) => presentCattle(
        item,
        breedById.get(item.breedId),
        performanceById.get(item.cattleId),
      ))
    } catch (e) {
      console.error('Falha ao buscar gado:', e)
      error.value = getApiErrorMessage(e, 'Não foi possível carregar o gado.')
    } finally {
      loading.value = false
    }
  }

  return {
    cattle,
    loading,
    error,
    fetchActiveCattle,
  }
}
