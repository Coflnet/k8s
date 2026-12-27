{{- /*
Selector of a Service that Argo Rollouts manages: the one it has in the cluster right now.
`force: true` in fleet.yaml replaces whole objects, so a selector missing here is cleared on every deployment.
Empty on the first install; Argo Rollouts fills it in then.
*/ -}}
{{- define "coflnet.rolloutServiceSelector" -}}
{{- with dig "spec" "selector" dict (lookup "v1" "Service" .namespace .name) -}}
selector:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}
