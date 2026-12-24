import { mount } from 'svelte';
import Desktop from './Desktop.svelte';
import '../../web/src/app.css';

mount(Desktop, { target: document.getElementById('app')! });
