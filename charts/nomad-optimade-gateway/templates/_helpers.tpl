{{- define "gateway.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "gateway.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "gateway.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{ include "gateway.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.image.tag | default .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "gateway.selectorLabels" -}}
app.kubernetes.io/name: {{ include "gateway.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/* The public URL: gateway.baseUrl, else the first ingress host and path. */}}
{{- define "gateway.baseUrl" -}}
{{- if .Values.gateway.baseUrl }}
{{- .Values.gateway.baseUrl | trimSuffix "/" }}
{{- else if .Values.ingress.enabled }}
{{- $host := index .Values.ingress.hosts 0 }}
{{- $path := (index $host.paths 0).path | trimSuffix "/" }}
{{- $scheme := ternary "https" "http" (gt (len .Values.ingress.tls) 0) }}
{{- printf "%s://%s%s" $scheme $host.host $path }}
{{- else }}
{{- fail "Set gateway.baseUrl (the public URL clients use), or enable the ingress." }}
{{- end }}
{{- end }}

{{/* The path of the public URL, e.g. "/optimade", or "" at the host's root. The gateway serves everything under it. */}}
{{- define "gateway.basePath" -}}
{{- (urlParse (include "gateway.baseUrl" .)).path | trimSuffix "/" }}
{{- end }}

{{/* A probe (list $ .Values.xxxProbe) with its httpGet path under gateway.basePath. */}}
{{- define "gateway.probe" -}}
{{- $root := index . 0 }}
{{- $probe := deepCopy (index . 1) }}
{{- with $probe.httpGet }}
{{- $_ := set . "path" (printf "%s%s" (include "gateway.basePath" $root) .path) }}
{{- end }}
{{- toYaml $probe }}
{{- end }}

{{- define "gateway.tokenSecret" -}}
{{- .Values.nomadApi.existingSecret | default (include "gateway.fullname" .) }}
{{- end }}
