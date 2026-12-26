{{- define "ia.name" -}}{{ .Release.Name }}-invoice-agent{{- end -}}
{{- define "ia.labels" -}}
app.kubernetes.io/name: invoice-agent
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end -}}
{{- define "ia.erpUrl" -}}
{{- if .Values.erp.url -}}{{ .Values.erp.url }}{{- else -}}http://{{ include "ia.name" . }}-odoo:8069{{- end -}}
{{- end -}}
{{- define "ia.apiKeySecret" -}}
{{- if .Values.erp.existingApiKeySecret -}}{{ .Values.erp.existingApiKeySecret }}{{- else -}}{{ include "ia.name" . }}-api-key{{- end -}}
{{- end -}}

{{- /* For the demo ERP's pods: no version label, so upgrading the agent does not restart the ERP. */ -}}
{{- define "ia.stableLabels" -}}
app.kubernetes.io/name: invoice-agent
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}
