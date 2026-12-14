export default {
  title: 'Digital Self',
  cleanUrls: true,
  description: '근거 기반 개인 인지 모델링·재현 시스템 설계 (정제본)',
  themeConfig: {
    nav: [
      { text: '설계', link: '/design/00-제품정의' },
      { text: '보안·개인정보', link: '/design/10-보안개인정보' },
      { text: 'AGENTS', link: '/AGENTS' },
      { text: 'GitHub', link: 'https://github.com/s22600080/digital-self' }
    ],
    sidebar: [
      { text: '설계', collapsed: false, items: [
        { text: '제품 정의', link: '/design/00-제품정의' },
        { text: '시스템 아키텍처', link: '/design/01-시스템아키텍처' },
        { text: '데이터 아키텍처', link: '/design/02-데이터아키텍처' },
        { text: '인지 엔진', link: '/design/04-인지엔진' },
        { text: 'LLM 추론 엔진', link: '/design/05-LLM추론엔진' },
        { text: '기억 아키텍처', link: '/design/06-기억아키텍처' },
        { text: '학습 전략', link: '/design/07-학습전략' },
        { text: '시뮬레이션 평가', link: '/design/08-시뮬레이션평가' },
        { text: '자율성 아키텍처', link: '/design/09-자율성아키텍처' },
        { text: '보안 및 개인정보', link: '/design/10-보안개인정보' },
        { text: '개발 로드맵', link: '/design/11-개발로드맵' },
        { text: '미결정 사항', link: '/design/12-미결정사항' }
      ]},
      { text: '빈 양식', collapsed: true, items: [
        { text: '원본등록', link: '/templates/원본등록' },
        { text: '증거추출', link: '/templates/증거추출' },
        { text: '모델업데이트', link: '/templates/모델업데이트' },
        { text: '판단시뮬레이션', link: '/templates/판단시뮬레이션' },
        { text: '평가기록', link: '/templates/평가기록' }
      ]}
    ],
    outline: 'deep'
  }
}
