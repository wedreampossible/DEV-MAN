<script lang="ts">
  let { name, size = 20 }: {name: string; size?: number} = $props();
  const paths: Record<string, string> = {
    plus:'M12 5v14 M5 12h14', home:'M3 10 12 3l9 7v10H5V10 M9 20v-7h6v7', folder:'M3 7V5h7l2 3h9v11H3V7z',
    layers:'m12 3 9 5-9 5-9-5 9-5z M3 12l9 5 9-5 M3 16l9 5 9-5',
    spark:'m14 3 1.9 6.1L22 11l-6.1 1.9L14 19l-1.9-6.1L6 11l6.1-1.9L14 3z M5 3v4 M3 5h4 M5 17v4 M3 19h4',
    box:'m12 3 9 5v9l-9 5-9-5V8z M3 8l9 5 9-5 M12 13v9 M7 5.7l9 5',
    check:'M8 4h8l4 4v12H4V4h4z M8 13l3 3 5-6', monitor:'M3 4h18v13H3z M9 21h6 M12 17v4',
    tools:'m14 4-2 4 4 4 4-2a6 6 0 0 1-8 5l-6 6-3-3 6-6a6 6 0 0 1 5-8z',
    radio:'M12 12h.01 M8.5 8.5a5 5 0 0 0 0 7 M15.5 8.5a5 5 0 0 1 0 7 M5.5 5.5a9.2 9.2 0 0 0 0 13 M18.5 5.5a9.2 9.2 0 0 1 0 13',
    book:'M3 5c4-1 7 0 9 2 2-2 5-3 9-2v14c-4-1-7 0-9 2-2-2-5-3-9-2z M12 7v14',
    arrow:'M5 12h14m-6-6 6 6-6 6', right:'m9 5 7 7-7 7', menu:'M3 6h18 M3 12h18 M3 18h18',
    Art:'m4 20 1-6L16 3l5 5-11 11z M13 6l5 5 M5 14l5 5',
    Games:'M7 8h10c3 0 4 3 5 8 0 3-2 4-4 2l-3-3H9l-3 3c-2 2-4 1-4-2 1-5 2-8 5-8z M7 10v4 M5 12h4 M16 11h.1 M18 13h.1',
    Photography:'M3 7h4l2-3h6l2 3h4v13H3z M16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0z',
    Music:'M8 17V6l11-3v12 M8 9l11-3 M8 17a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0z M19 15a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0z',
    Hardware:'M6 6h12v12H6z M9 9h6v6H9z M9 2v4 M15 2v4 M9 18v4 M15 18v4 M2 9h4 M2 15h4 M18 9h4 M18 15h4',
  };
</script>
<svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={paths[name] ?? paths.folder}/></svg>
