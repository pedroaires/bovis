import { parseDecimal } from "@/shared/utils/parsers/numberParser";
import { ref, computed } from 'vue';
import api, { createIdempotencyKey, getApiErrorMessage } from "@/services/api";
import { normalizeValor } from "@/shared/utils/formatters/currencyFormatter";
import { normalizePeso } from "@/shared/utils/formatters/weightFormatter";

export function useRegisterSale(){
    const saleItems = ref([]);
    const error = ref(null);
    const submitting = ref(false);
    let pendingKey = null;
    let pendingFingerprint = null;
    const form = ref({
        data: '',
        descricao: '',
        modeloTransacao: 'PESO',
        contraParte: '',
        valorTotal: '',
    })

    function createFromSelection(selected, cattleList){
        const sel = Array.isArray(selected) ? selected.filter(Boolean) : []
        const cattleById = new Map(cattleList.map(c => [c.id, c]))

        saleItems.value = sel.map(s => {
            const cattle = (typeof s === 'object' && s != null) ? s : cattleById.get(s)
            if(!cattle) return null

            return{
                boiId: cattle.id,
                numero: cattle.numero,
                raca: cattle.raca,
                valor: null,
                peso: cattle.peso ?? null,
                valorStr: '',
                pesoStr: cattle.peso != null ? String(cattle.peso) : '',
            }
        }).filter(Boolean)

        return saleItems.value.length > 0
    }

    const totalValue = computed(() => 
        saleItems.value.reduce((acc, item) => acc + (item.valor ?? 0), 0)
    )

    const totalValueFormatted = computed(() => 
        totalValue.value.toFixed(2)
    )

    function buildPayload() {
        return {
            transactionDate: String(form.value.data).slice(0, 10),
            pricingModel: 'BY_HEAD',
            counterparty: String(form.value.contraParte ?? '').trim(),
            description: form.value.descricao || null,
            adjustment: 0,
            items: saleItems.value.map((item) => {
                const commercialWeight = parseDecimal(item.peso);
                return {
                    cattleId: item.boiId,
                    ...(commercialWeight > 0 ? { commercialWeight } : {}),
                    unitPrice: item.valor,
                };
            }),
        };
    }

    function clear() {
        form.value = { data: '', descricao: '', modeloTransacao: 'PESO', contraParte: '', valorTotal: '' }
        saleItems.value = []
        pendingKey = null
        pendingFingerprint = null
    }

    async function submit(onSuccess){
        submitting.value = true
        error.value = ''

        try {
            const payload = buildPayload();
            const fingerprint = JSON.stringify(payload);
            if (!pendingKey || pendingFingerprint !== fingerprint) {
                pendingKey = createIdempotencyKey();
                pendingFingerprint = fingerprint;
            }
            await api.createVenda(payload, pendingKey);
            
            clear()
            if (onSuccess) onSuccess()
        } catch(e){
            console.error('Erro ao cadastrar venda:', e)
            error.value = e?.response
                ? getApiErrorMessage(e, 'Erro ao cadastrar a venda.')
                : e.message || 'Erro ao cadastrar a venda.'
        } finally {
            submitting.value = false
        }
    }
    return {
        form,
        saleItems,
        totalValueFormatted,
        submitting,
        error,
        createFromSelection,
        normalizePeso,
        normalizeValor,
        submit
    }
}
