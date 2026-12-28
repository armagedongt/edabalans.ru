let chats = []
const element = selector => document.querySelector(selector)
const main = element('main')
const list = element('#list')
const historyPanel = element('#history')
const contact = element('#contact')
const search = element('#message')
const peer = element('#peer')
let active
let target = null
let query = ''
function node(tag, text='', className=''){
  const item = document.createElement(tag)
  item.textContent = text
  item.className = className
  return item
}
function avatar(chat){
  const initials = chat.name.replace(/^@/,'').split(/[_ ]+/).slice(0,2).map(word=>word[0]).join('')
  const item = node('span',initials.toUpperCase(),'avatar')
  item.dataset.id = chats.indexOf(chat)
  if(chat.avatar?.key){
    const photo = node('img')
    photo.alt = ''
    photo.loading = 'lazy'
    photo.src = './media/'+encodeURIComponent(chat.avatar.key)
    photo.onerror = ()=>photo.remove()
    item.append(photo)
  }
  return item
}
function externalLink(url,label){
  const link = node('a',label)
  link.href = url
  link.target = '_blank'
  link.rel = 'noopener noreferrer'
  return link
}
function profileLink(chat){
  const username = chat.username?.replace(/^@/,'')
  if(!username || !/^[a-z0-9_][a-z0-9_.]{0,29}$/i.test(username) || username.endsWith('.') || username.includes('..')) return null
  const link = externalLink('https://www.instagram.com/'+username+'/', 'Открыть профиль')
  link.className = 'profile'
  link.setAttribute('aria-label','Открыть профиль @'+username+' в Instagram')
  return link
}
function messageText(container,text){
  let start = 0
  for(const match of text.matchAll(/https?:\/\/[^\s<>"'«»]+/gi)){
    let address = match[0].replace(/[.,!?;:]+$/,'')
    if(address.endsWith(')') && !address.includes('(')) address = address.slice(0,-1)
    let url
    try{
      url = new URL(address)
    }catch{
      continue
    }
    if(url.username || url.password || !['http:','https:'].includes(url.protocol)) continue
    highlight(container,text.slice(start,match.index))
    const link = externalLink(url.href,'')
    highlight(link,address)
    container.append(link)
    start = match.index+address.length
  }
  highlight(container,text.slice(start))
}
function date(message){
  return new Date(message.time).toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric',timeZone:'Europe/Moscow'})
}
function clock(message){
  return message.time.slice(11,16)
}
function highlight(container,text){
  const offset = query ? text.toLowerCase().indexOf(query) : -1
  if(offset<0){
    container.append(text)
    return
  }
  container.append(text.slice(0,offset),node('mark',text.slice(offset,offset+query.length)),text.slice(offset+query.length))
}
function searchableText(message){
  const links = [...(message.links || []),...(message.buttons || [])]
  return [message.text,...links.map(link=>link.label+' '+link.url)].join(' ')
}
function renderList(){
  list.replaceChildren()
  const person = contact.value.trim().toLowerCase().replace(/^@/,'')
  for(const chat of chats){
    const identities = [chat.name, chat.username, chat.nickname, chat.login]
    if(person && !identities.some(value=>value?.toLowerCase().includes(person))) continue
    const rows = query
      ? chat.messages.filter(message=>searchableText(message).toLowerCase().includes(query)).reverse()
      : [chat.messages.at(-1)]
    for(const message of rows){
      const button = node('button')
      button.setAttribute('aria-current',chat===active && (!query || target===message))
      const info = node('span','','info')
      const preview = node('span','','preview')
      preview.append(node('b',message.out?'Вы: ':'Собеседник: '))
      const attachment = message.images[0]
      const label = attachment?.type === 'video/mp4' ? 'Видео' : attachment ? 'Фото' : 'Вложение недоступно'
      highlight(preview,searchableText(message) || label)
      info.append(node('time',date(message).replace(/ г\.$/,'')+' · '+clock(message)),node('span',chat.name,'name'),preview)
      button.append(avatar(chat),info)
      button.onclick = ()=>{
        active = chat
        target = query ? message : null
        main.classList.add('open')
        renderList()
        renderHistory()
      }
      list.append(button)
    }
  }
  if(!list.children.length) list.append(node('p',query?'Сообщений не найдено':'Диалогов не найдено'))
}
function renderHistory(){
  const identity = node('div','','info')
  identity.append(node('div',active.name,'name'))
  if(active.username && active.name !== '@'+active.username) identity.append(node('small','@'+active.username))
  peer.replaceChildren(avatar(active),identity)
  const profile = profileLink(active)
  if(profile) peer.append(profile)
  historyPanel.replaceChildren()
  let previousDate = ''
  for(const message of active.messages){
    const day = date(message)
    if(day!==previousDate) historyPanel.append(node('div',day,'date'))
    previousDate = day
    const bubble = node('article','',message.out?'out':'')
    bubble.setAttribute('aria-label',message.out?'Вы':active.name)
    if(target===message) bubble.classList.add('target')
    if(message.template) highlight(bubble,message.text)
    else messageText(bubble,message.text)
    for(const entry of message.links || []){
      if(!entry.url.startsWith('https://www.instagram.com/')) continue
      const link = externalLink(entry.url,'')
      link.className = 'shared-link'
      highlight(link,entry.label+' · '+entry.url)
      bubble.append(link)
    }
    for(const entry of message.buttons || []){
      let url
      try{
        url = new URL(entry.url)
      }catch{
        continue
      }
      if(!['http:','https:'].includes(url.protocol) || url.username || url.password) continue
      const link = externalLink(url.href,'')
      link.className = 'shared-link'
      highlight(link,entry.label+' · '+url.hostname)
      bubble.append(link)
    }
    for(const image of message.images){
      if(image){
        const video = image.type === 'video/mp4'
        const media = node(video ? 'video' : 'img')
        if(video){
          media.controls = true
          media.preload = 'none'
          media.setAttribute('aria-label','Видео из сообщения')
        }else media.alt = 'Фото из сообщения'
        media.src = './media/'+encodeURIComponent(image.key)
        bubble.append(media)
      }else bubble.append(node('small','Вложение недоступно'))
    }
    bubble.append(node('time',clock(message)))
    historyPanel.append(bubble)
  }
  const match = historyPanel.querySelector('.target')
  if(match) match.scrollIntoView({block:'center'})
  else historyPanel.scrollTop = historyPanel.scrollHeight
}
function updateFilters(){
  element('#clear-contact').hidden = !contact.value
  element('#clear-message').hidden = !search.value
  renderList()
}
contact.oninput = updateFilters
search.oninput = ()=>{
  query = search.value.trim().toLowerCase()
  target = null
  updateFilters()
  if(active) renderHistory()
}
for(const field of [contact, search]){
  element('#clear-'+field.id).onclick = ()=>{
    field.value = ''
    field.oninput()
    field.focus()
  }
}
element('#back').onclick = ()=>main.classList.remove('open')
async function loadArchive(){
  try{
    const response = await fetch('./messages',{cache:'no-store',credentials:'same-origin'})
    if(response.status === 403){
      location.replace('/admin?next=/admin/instagram-direct/')
      return
    }
    if(!response.ok) throw new Error()
    chats = await response.json()
    active = chats[0]
    renderList()
    if(active) renderHistory()
  }catch{
    list.replaceChildren(node('p','Архив пока недоступен. Обновите страницу.'))
  }
}
loadArchive()
