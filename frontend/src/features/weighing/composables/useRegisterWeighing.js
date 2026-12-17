import { ref , computed} from 'vue';
import api, { createIdempotencyKey, getApiErrorMessage } from '@/services/api';

export function useRegisterWeighing(){
    const weighingItems = ref([])
    const error = ref (null)
    const submitting = ref(false)
    const weighingDate = ref(new Date().toISOString().slice(0, 10))
    let pendingKey = null
    let pendingPayload = null
    
    const canSubmit = computed(() => {
        if (!weighingDate.value || weighingItems.value.length === 0) {
            return false
        }
        return weighingItems.value.every(item => item.peso !== null && item.peso > 0)
    })
    function createFromSelection(selected, cattleList){
        const sel = Array.isArray(selected.value) ? selected.value.filter(Boolean) : []
        const byId = new Map(cattleList.value.map(x => [x.id, x]))

        weighingItems.value = sel.map(s => {
            const c = (typeof s === 'object' && s !== null) ? s : byId.get(s)
            if (!c) return null
            return {
            boiId: c.id,
            numero: c.numero,
            raca: c.raca,
            peso: null,
            pesoStr: '',
            descricao: '',
            }
        }).filter(Boolean)

        return weighingItems.value.length > 0
    }
    function clear(){
        weighingItems.value = []
        weighingDate.value = new Date().toISOString().slice(0, 10)
        pendingKey = null
        pendingPayload = null
    }
    function buildPayload(){
        const items = weighingItems.value.map(it => ({
                cattleId: it.boiId,
                weight: it.peso,
                description: it.descricao || null,
                recordedDate: weighingDate.value,
            }))
        return {
            items,
        }
    }
    async function submit(onSuccess){
        try {
            submitting.value = true
            error.value = ''
            const payload = buildPayload()
            const serializedPayload = JSON.stringify(payload)
            if (!pendingKey || pendingPayload !== serializedPayload) {
                pendingKey = createIdempotencyKey()
                pendingPayload = serializedPayload
            }
            await api.createWeighingBatch(payload, pendingKey)
            clear()
            if(onSuccess) onSuccess()

        } catch (e) {
            error.value = getApiErrorMessage(e, 'Falha ao cadastrar a pesagem.')
        } finally {
            submitting.value = false
        }

    }
    return {
        weighingItems,
        weighingDate,
        submitting,
        error,
        canSubmit,
        createFromSelection,
        submit
    }
}
