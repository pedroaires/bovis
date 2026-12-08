<template>
    <v-alert v-if="error" type="error" variant="tonal" class="mb-4">
        {{ error }}
    </v-alert>
    <ServerDataTable
        title="Desempenho do Gado"
        :headers="headers"
        :items="cattleSummary"
        :total-items="totalElements"
        :loading="loading"
        :filters="filters"
        :filter-labels="filterLabels"
        :filter-formatters="filterFormatters"
        @apply-filters="onApplyFilters"
        @update:options="handleOptionsUpdate"
    >
        <!-- Slot de Filtros -->
        <template #filters="{ filters }">
            <v-row dense>
                <v-col cols="12" sm="6" md="3">
                    <v-text-field
                        v-model="filters.numeroBoi"
                        label="Número do Boi"
                        type="text"
                        variant="outlined"
                        density="compact"
                        clearable
                        hide-details
                    />
                </v-col>

                <v-col cols="12" sm="6" md="3">
                    <v-select
                        v-model="filters.racaId"
                        :items="racas"
                        item-title="displayName"
                        item-value="id"
                        label="Raça"
                        variant="outlined"
                        density="compact"
                        clearable
                        hide-details
                    />
                </v-col>

                <v-col cols="12" sm="6" md="3">
                    <v-select
                        v-model="filters.estadoBoi"
                        :items="estadosOptions"
                        label="Estado do Boi"
                        variant="outlined"
                        density="compact"
                        clearable
                        hide-details
                    />
                </v-col>

            </v-row>
        </template>

        <!-- Slots personalizados da tabela -->
        <template #[`item.estadoBoi`]="{ item }">
            <v-chip :color="getStatusColor(item.estadoBoi)" size="small">
                {{ getStatusLabel(item.estadoBoi) }}
            </v-chip>
        </template>
        <template #[`item.gmd`]="{ item }">
            <v-chip
                :color="getGMDColor(item.gmd)"
                variant="flat"
                size="small"
            >
                {{ formatGMD(item.gmd)}} kg/dia
            </v-chip>
        </template>

        <template #[`item.pesoAtual`]="{ item }">
            {{ formatPeso(item.pesoAtual) }}
        </template>

        <template #[`item.actions`]="{ item }">
            <v-btn
                icon="mdi-chart-line"
                variant="text"
                color="primary"
                size="small"
                @click="openDetails(item)"
            />
        </template>
    </ServerDataTable>

    <!-- Modal de Detalhes -->
    <CattleDetailModal
        v-model="showDetailsDialog"
        :cattle="selectedCattle"
    />
</template>
<script setup>
import CattleDetailModal from '@/features/cattle/components/CattleDetailModal.vue';
import { getGMDColor } from "@/shared/utils/helpers/styleHelpers"
import { formatPeso, formatGMD } from "@/shared/utils/formatters/weightFormatter"
import { useCattleStatus } from '@/shared/composables/useCattleStatus';

import { useCattlePerformance } from '../composables/useCattlePerformance';
import { useCattleFilters } from '../composables/useCattleFilters';
import { ref, onMounted } from 'vue';
import ServerDataTable from '@/shared/components/ServerDataTable.vue';


const {
    cattleSummary,
    loading,
    error,
    totalElements,
    options,
    headers,
    fetchCattleSummary,
    onOptionsUpdate,
} = useCattlePerformance();

const {
    filters,
    filterLabels,
    estadosOptions,
    racas,
    filterFormatters,
} = useCattleFilters();

const showDetailsDialog = ref(false)
const selectedCattle = ref(null)
const { getColor: getStatusColor, getLabel: getStatusLabel } = useCattleStatus();



function onApplyFilters(newFilters) {
    filters.value = { ...newFilters }
    options.value.page = 1
    fetchCattleSummary(filters.value)
}

function handleOptionsUpdate(newOptions) {
    onOptionsUpdate(newOptions, filters.value)
}

function openDetails(cattle) {
    selectedCattle.value = cattle
    showDetailsDialog.value = true
}

onMounted(() => {
    fetchCattleSummary(filters.value)
})
</script>
